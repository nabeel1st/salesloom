"""Hybrid search for small in-memory corpora: BM25 + dense cosine (FastEmbed), fused with RRF.

Generic: used for company knowledge cards and for RFP text. A document is a dict with `id` and
`text` (other keys are kept as metadata and can be filtered on with `where`).

- A hit must clear a relevance floor on an absolute signal (dense cosine, or the BM25 score as a
  share of the best score the query could reach). Qualified hits are ordered by RRF. Nothing is
  returned just to fill `top_k`; `found` is false when nothing qualifies.
- Without an embedder the index runs on BM25 alone and reports `degraded: true`.
- Optional cross-encoder rerank of the top qualified candidates, with a floor on its score (the
  benchmark showed it is what lets the engine say "nothing relevant"). Unavailable -> `reranked: false`.
- Privacy is the caller's job: build one index per audience from already-projected documents.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset("a an and are as at be by for from has have in is it of on or our the this to was were with we you your".split())


def tokenize(text: str) -> List[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class _Model:
    """A FastEmbed model loaded once per process, offline-first. `get()` returns None if unavailable."""

    _cache: Dict[tuple, Any] = {}
    _lock = threading.Lock()

    def __init__(self, model: Any) -> None:
        self.model = model

    @staticmethod
    def _factory(model_name: str, **kwargs: Any) -> Any:
        raise NotImplementedError

    @classmethod
    def get(cls, model_name: Optional[str]) -> Optional[Any]:
        if not model_name:
            return None
        with cls._lock:
            key = (cls.__name__, model_name)
            if key not in cls._cache:
                cls._cache[key] = cls._load(model_name)
            return cls._cache[key]

    @classmethod
    def _load(cls, model_name: str) -> Optional[Any]:
        try:
            try:
                return cls(cls._factory(model_name, local_files_only=True))
            except Exception:
                if os.environ.get("HF_HUB_OFFLINE") == "1":
                    return None
                return cls(cls._factory(model_name))
        except Exception:
            return None


class Reranker(_Model):
    @staticmethod
    def _factory(model_name: str, **kwargs: Any) -> Any:
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        return TextCrossEncoder(model_name=model_name, **kwargs)

    def scores(self, query: str, texts: List[str]) -> List[float]:
        return [float(s) for s in self.model.rerank(query, texts)] if texts else []


class Embedder(_Model):
    @staticmethod
    def _factory(model_name: str, **kwargs: Any) -> Any:
        from fastembed import TextEmbedding
        return TextEmbedding(model_name=model_name, **kwargs)

    @staticmethod
    def _normalize(vectors: Sequence[Any]) -> np.ndarray:
        arr = np.asarray(list(vectors), dtype=np.float32)
        return arr / np.clip(np.linalg.norm(arr, axis=1, keepdims=True), 1e-12, None)

    def embed(self, texts: List[str]) -> np.ndarray:
        return self._normalize(self.model.embed(texts)) if texts else np.zeros((0, 0), dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        embed = getattr(self.model, "query_embed", self.model.embed)
        return self._normalize(embed([text]))[0]


class BM25:
    def __init__(self, docs: List[List[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tf = [{} for _ in docs]
        df: Dict[str, int] = {}
        for counts, tokens in zip(self.tf, docs):
            for t in tokens:
                counts[t] = counts.get(t, 0) + 1
            for t in counts:
                df[t] = df.get(t, 0) + 1
        self.lengths = np.array([len(d) for d in docs], dtype=np.float32)
        self.avg = float(self.lengths.mean()) if len(docs) else 0.0
        n = len(docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, query: List[str]) -> tuple[np.ndarray, float]:
        """Scores for every document, and the best score this query could reach (for normalizing)."""
        out = np.zeros(len(self.tf), dtype=np.float32)
        terms = [t for t in dict.fromkeys(query) if t in self.idf]
        norm = self.k1 * (1 - self.b + self.b * self.lengths / (self.avg or 1.0))
        for t in terms:
            tf = np.array([counts.get(t, 0) for counts in self.tf], dtype=np.float32)
            out += self.idf[t] * tf * (self.k1 + 1) / (tf + norm)
        ceiling = sum(self.idf[t] * (self.k1 + 1) for t in terms)
        return out, ceiling


class SearchIndex:
    def __init__(self, docs: List[Dict[str, Any]], vectors: Optional[np.ndarray] = None, model: Optional[str] = None) -> None:
        self.docs = docs
        self.vectors = vectors if vectors is not None and len(vectors) == len(docs) else None
        self.model = model
        self.bm25 = BM25([tokenize(d["text"]) for d in docs])

    @property
    def degraded(self) -> bool:
        return self.vectors is None

    @classmethod
    def build(cls, docs: List[Dict[str, Any]], model: Optional[str] = None,
              cache: Optional[Dict[str, np.ndarray]] = None) -> "SearchIndex":
        """`cache` maps text -> vector so identical texts (e.g. across audiences) are embedded once."""
        embedder = Embedder.get(model)
        vectors = None
        if embedder is not None and docs:
            cache = cache if cache is not None else {}
            todo = list(dict.fromkeys(d["text"] for d in docs if d["text"] not in cache))
            for text, vec in zip(todo, embedder.embed(todo)):
                cache[text] = vec
            vectors = np.stack([cache[d["text"]] for d in docs])
        return cls(docs, vectors, model if vectors is not None else None)

    def search(self, query: str, *, top_k: int = 5, where: Optional[Dict[str, Any]] = None,
               dense_floor: float = 0.6, bm25_floor: float = 0.3, rrf_k: int = 60,
               rerank: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """`rerank`: {"model": ..., "candidates": 10, "floor": -6.0} or None."""
        allowed = np.array([_matches(d, where) for d in self.docs], dtype=bool)
        bm25, ceiling = self.bm25.scores(tokenize(query))
        bm25n = bm25 / ceiling if ceiling else np.zeros_like(bm25)
        dense = None
        embedder = Embedder.get(self.model) if self.vectors is not None else None
        if embedder is not None:
            dense = self.vectors @ embedder.embed_query(query)
        qualified = allowed & ((bm25n >= bm25_floor) | (dense >= dense_floor if dense is not None else False))
        fused = np.zeros(len(self.docs), dtype=np.float64)
        for signal in (bm25n, dense):
            if signal is None:
                continue
            order = [i for i in np.argsort(-signal) if allowed[i] and signal[i] > 0]
            for rank, i in enumerate(order):
                fused[i] += 1.0 / (rrf_k + rank + 1)
        ranked = sorted(np.flatnonzero(qualified), key=lambda i: -fused[i])
        scores: Dict[int, float] = {}
        reranker = Reranker.get(rerank.get("model")) if rerank else None
        if reranker is not None:
            pool = ranked[: int(rerank.get("candidates", 10))]
            scores = dict(zip(pool, reranker.scores(query, [self.docs[i]["text"] for i in pool])))
            ranked = [i for i in sorted(pool, key=lambda i: -scores[i]) if scores[i] >= float(rerank.get("floor", float("-inf")))]
        hits = [{**self.docs[i], "score": round(float(fused[i]), 6), "bm25": round(float(bm25n[i]), 4),
                 "dense": None if dense is None else round(float(dense[i]), 4),
                 "rerank": round(scores[i], 3) if i in scores else None} for i in ranked[:top_k]]
        return {"query": query, "found": bool(hits), "degraded": dense is None, "reranked": reranker is not None, "results": hits}

    # -------------------------------------------------------------- persistence

    def save(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        (path / "docs.json").write_text(json.dumps(self.docs, ensure_ascii=False), encoding="utf-8")
        (path / "index.json").write_text(json.dumps({"model": self.model, "count": len(self.docs)}), encoding="utf-8")
        if self.vectors is not None:
            np.save(path / "vectors.npy", self.vectors)

    @classmethod
    def load(cls, path: Path) -> "SearchIndex":
        docs = json.loads((path / "docs.json").read_text(encoding="utf-8"))
        meta = json.loads((path / "index.json").read_text(encoding="utf-8"))
        vectors = np.load(path / "vectors.npy") if (path / "vectors.npy").is_file() else None
        return cls(docs, vectors, meta.get("model"))


def _matches(doc: Dict[str, Any], where: Optional[Dict[str, Any]]) -> bool:
    for key, wanted in (where or {}).items():
        value = doc.get(key)
        if isinstance(wanted, (list, tuple, set)):
            if value not in wanted:
                return False
        elif value != wanted:
            return False
    return True
