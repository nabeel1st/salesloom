"""Unified Hybrid RAG Retrieval Pipeline (`engines/rag/`).

Consolidates the complete retrieval stack into one self-contained module:
  1. Rank & Score Fusion (`RankedCandidate`, `reciprocal_rank_fusion`, `relative_score_fusion`)
  2. Local ONNX Cross-Encoder Reranker (`LocalCrossEncoderReranker` + canonical/recency/version boosts)
  3. Token-Budgeted Context Assembly (`ContextBuilder`, `ContextAssembly`)
  4. Hybrid KnowledgeRetriever (Dense LanceDB + Sparse BM25 + PrivacyGuard governance)
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
from typing import Any, Callable, Dict, List, Literal, Mapping, Optional, Sequence

from engines.rag.core.indexer import KnowledgeSyncService, get_cached_embedder
from engines.rag.core.privacy import PrivacyGuard
from engines.rag.core.schemas import GovernanceAudit, load_rag_settings, resolve_rag_paths
from server.core.schemas import CitedEvidence


# ==============================================================================
# 1. Rank & Score Fusion
# ==============================================================================

@dataclass
class RankedCandidate:
    chunk_id: str
    record: Dict[str, Any]
    scores: Dict[str, float] = field(default_factory=dict)
    ranks: Dict[str, int] = field(default_factory=dict)
    fused_score: float = 0.0
    reranker_score: Optional[float] = None
    final_score: float = 0.0


def _collect_candidates(
    result_lists: Mapping[str, Sequence[tuple[str, float, Dict[str, Any]]]],
) -> Dict[str, RankedCandidate]:
    by_id: Dict[str, RankedCandidate] = {}
    for retriever, entries in result_lists.items():
        for rank_idx, (cid, score, rec) in enumerate(entries, start=1):
            cand = by_id.get(cid)
            if cand is None:
                cand = RankedCandidate(chunk_id=cid, record=rec)
                by_id[cid] = cand
            cand.scores[retriever] = float(score)
            cand.ranks[retriever] = rank_idx
    return by_id


def reciprocal_rank_fusion(
    result_lists: Mapping[str, Sequence[tuple[str, float, Dict[str, Any]]]],
    top_k: int,
    *,
    k: int = 60,
    weights: Optional[Mapping[str, float]] = None,
) -> List[RankedCandidate]:
    """Combines ranked retriever lists via RRF(d) = sum_i w_i / (k + rank_i(d))."""
    if k < 1:
        raise ValueError("rrf k must be >= 1")
    w = dict(weights or {})
    by_id = _collect_candidates(result_lists)
    for cand in by_id.values():
        cand.fused_score = sum(w.get(name, 1.0) / (k + rank) for name, rank in cand.ranks.items())
        cand.final_score = cand.fused_score
    ordered = sorted(by_id.values(), key=lambda c: (-c.fused_score, min(c.ranks.values()), c.chunk_id))
    return ordered[:top_k]


def relative_score_fusion(
    result_lists: Mapping[str, Sequence[tuple[str, float, Dict[str, Any]]]],
    top_k: int,
    *,
    weights: Optional[Mapping[str, float]] = None,
) -> List[RankedCandidate]:
    """Min-max normalizes each retriever's scores and applies weighted linear combination."""
    w = dict(weights or {})
    by_id = _collect_candidates(result_lists)
    norms: Dict[str, tuple[float, float]] = {}
    for name, entries in result_lists.items():
        if entries:
            vals = [float(s) for _, s, _ in entries]
            norms[name] = (min(vals), max(vals))

    for cand in by_id.values():
        total = 0.0
        for name, score in cand.scores.items():
            lo, hi = norms[name]
            norm = 1.0 if hi == lo else (score - lo) / (hi - lo)
            total += w.get(name, 1.0) * norm
        cand.fused_score = total
        cand.final_score = total
    ordered = sorted(by_id.values(), key=lambda c: (-c.fused_score, c.chunk_id))
    return ordered[:top_k]


# ==============================================================================
# 2. Local ONNX Cross-Encoder Reranker
# ==============================================================================

_RERANKER_CACHE: Dict[str, Any] = {}
_RERANKER_LOCK = threading.Lock()


def _get_cached_cross_encoder(model_name: str) -> Optional[Any]:
    with _RERANKER_LOCK:
        cached = _RERANKER_CACHE.get(model_name)
        if cached is not None:
            return cached if cached is not False else None
        try:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            try:
                instance = TextCrossEncoder(model_name=model_name, local_files_only=True)
            except Exception:
                if os.environ.get("HF_HUB_OFFLINE") == "1":
                    raise
                instance = TextCrossEncoder(model_name=model_name)
            _RERANKER_CACHE[model_name] = instance
            return instance
        except Exception:
            _RERANKER_CACHE[model_name] = False
            return None


class LocalCrossEncoderReranker:
    """Scores `(query, section + chunk)` pairs locally and fails open cleanly if unavailable."""

    def __init__(
        self,
        model_name: str = "Xenova/ms-marco-MiniLM-L-6-v2",
        *,
        enabled: bool = True,
        batch_size: int = 16,
        include_section: bool = True,
        score_fn: Optional[Callable[[str, List[str]], List[float]]] = None,
    ) -> None:
        self.model_name = model_name
        self.enabled = enabled
        self.batch_size = batch_size
        self.include_section = include_section
        self._score_fn = score_fn

    def _score_texts(self, query: str, docs: List[str]) -> Optional[List[float]]:
        if self._score_fn is not None:
            return [float(x) for x in self._score_fn(query, docs)]
        encoder = _get_cached_cross_encoder(self.model_name)
        if encoder is None:
            return None
        return [float(s) for s in encoder.rerank(query, docs, batch_size=self.batch_size)]

    @staticmethod
    def _recency_weight(doc_date: Optional[str], half_life_days: float, min_weight: float) -> float:
        if not doc_date or half_life_days <= 0:
            return 1.0
        try:
            dt = datetime.strptime(str(doc_date).strip()[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except Exception:
            return 1.0
        days_old = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)
        weight = 1.0 / (1.0 + (days_old / half_life_days))
        return max(min_weight, min(1.0, weight))

    def rerank(
        self,
        query: str,
        candidates: Sequence[RankedCandidate],
        top_n: int,
        *,
        canonical_multiplier: float = 1.35,
        older_version_multiplier: float = 0.55,
        recency_half_life_days: float = 365.0,
        recency_min_weight: float = 0.72,
    ) -> List[RankedCandidate]:
        cands = list(candidates)
        if not cands:
            return []

        def _row_multiplier(rec: Dict[str, Any]) -> float:
            mult = canonical_multiplier if rec.get("is_canonical") else 1.0
            if rec.get("is_older_version"):
                mult *= older_version_multiplier
            return mult

        if self.enabled:
            docs: List[str] = []
            for cand in cands:
                text = str(cand.record.get("text") or "")
                sec = str(cand.record.get("section_path") or "").strip()
                docs.append(f"{sec}\n{text}" if (self.include_section and sec) else text)
            try:
                scores = self._score_texts(query, docs)
            except Exception:
                scores = None

            if scores is not None and len(scores) == len(cands):
                lo, hi = min(scores), max(scores)
                for cand, raw_score in zip(cands, scores):
                    cand.reranker_score = float(raw_score)
                    norm = 1.0 if hi == lo else 0.05 + 0.95 * ((raw_score - lo) / (hi - lo))
                    mult = _row_multiplier(cand.record)
                    rec_w = self._recency_weight(cand.record.get("doc_date"), recency_half_life_days, recency_min_weight)
                    cand.final_score = round(norm * mult * rec_w, 6)
                cands.sort(key=lambda c: (-c.final_score, -(c.reranker_score or 0.0), -c.fused_score))
                return cands[:top_n]

        for cand in cands:
            mult = _row_multiplier(cand.record)
            rec_w = self._recency_weight(cand.record.get("doc_date"), recency_half_life_days, recency_min_weight)
            cand.final_score = round(cand.fused_score * mult * rec_w, 6)
        cands.sort(key=lambda c: (-c.final_score, -c.fused_score))
        return cands[:top_n]


# ==============================================================================
# 3. Token-Budgeted Context Assembly
# ==============================================================================

_WORD_RE = re.compile(r"\w+", re.UNICODE)


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def _shingles(text: str, n: int = 5) -> frozenset[tuple[str, ...]]:
    words = _WORD_RE.findall(text.lower())
    if len(words) < n:
        return frozenset({tuple(words)}) if words else frozenset()
    return frozenset(tuple(words[i : i + n]) for i in range(len(words) - n + 1))


def _jaccard(a: frozenset[tuple[str, ...]], b: frozenset[tuple[str, ...]]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass
class ContextAssembly:
    selected: List[RankedCandidate]
    formatted_text: str
    token_count: int
    dropped: List[Dict[str, Any]] = field(default_factory=list)


class ContextBuilder:
    """Prunes exact & near-duplicate overlapping chunks, groups by document, and enforces token budget."""

    def __init__(
        self,
        *,
        max_tokens: int = 3500,
        dedup_threshold: float = 0.85,
        ordering: Literal["grouped", "relevance"] = "grouped",
        citation_prefix: str = "source",
    ) -> None:
        self.max_tokens = max_tokens
        self.dedup_threshold = dedup_threshold
        self.ordering = ordering
        self.citation_prefix = citation_prefix

    def build(self, candidates: Sequence[RankedCandidate], *, max_items: Optional[int] = None) -> ContextAssembly:
        selected: List[RankedCandidate] = []
        dropped: List[Dict[str, Any]] = []
        seen_checksums: set[str] = set()
        seen_shingles: List[tuple[str, frozenset[tuple[str, ...]]]] = []
        used_tokens = 0

        for cand in candidates:
            if max_items is not None and len(selected) >= max_items:
                break
            text = str(cand.record.get("text") or "").strip()
            if not text:
                continue
            checksum = str(cand.record.get("checksum") or hashlib.sha256(text.encode("utf-8")).hexdigest())
            if checksum in seen_checksums:
                dropped.append({"chunk_id": cand.chunk_id, "reason": "duplicate_exact"})
                continue

            sh = _shingles(text)
            dup = next((cid for cid, osh in seen_shingles if _jaccard(sh, osh) >= self.dedup_threshold), None)
            if dup is not None:
                dropped.append({"chunk_id": cand.chunk_id, "reason": "near_duplicate", "of": dup})
                continue

            cost = _estimate_tokens(text) + 22
            if selected and used_tokens + cost > self.max_tokens:
                dropped.append({"chunk_id": cand.chunk_id, "reason": "token_budget", "tokens": cost})
                continue

            used_tokens += cost
            seen_checksums.add(checksum)
            seen_shingles.append((cand.chunk_id, sh))
            selected.append(cand)

        ordered = list(selected)
        if self.ordering == "grouped" and ordered:
            doc_first_rank: Dict[str, int] = {}
            for idx, cand in enumerate(ordered):
                src = str(cand.record.get("source_file") or "")
                doc_first_rank.setdefault(src, idx)
            ordered.sort(
                key=lambda c: (
                    doc_first_rank[str(c.record.get("source_file") or "")],
                    int(c.record.get("chunk_index", 0)),
                )
            )

        lines: List[str] = []
        for idx, cand in enumerate(ordered, start=1):
            rec = cand.record
            src = rec.get("source_file", "unknown")
            sec = rec.get("section_path", "General")
            page = rec.get("page_or_row", "N/A")
            ver = rec.get("doc_version") or ""
            dt = rec.get("doc_date") or ""
            meta_suffix = " • ".join(p for p in (ver, dt) if p)
            meta_str = f" • {meta_suffix}" if meta_suffix else ""
            if self.citation_prefix != "source":
                tag = "[ACTIVE RFP REQUIREMENT]"
            elif rec.get("is_canonical"):
                tag = f"[CURRENT AUTHORITATIVE{meta_str}]"
            else:
                tag = f"[HISTORICAL REF{meta_str} — Superseded if contradicted by Current Authoritative]"
            text = str(rec.get("text") or "").strip()
            lines.append(
                f"[{idx}] [{self.citation_prefix}: {src}, {sec}, {page}] {tag}\n{text}"
            )

        return ContextAssembly(
            selected=ordered,
            formatted_text="\n\n".join(lines),
            token_count=used_tokens,
            dropped=dropped,
        )


# ==============================================================================
# 4. Hybrid KnowledgeRetriever
# ==============================================================================

def _tokenize(text: str) -> List[str]:
    return re.findall(r"[a-zA-Z0-9_-]+", text.lower())


def _pure_python_bm25(corpus: List[List[str]], query_tokens: List[str], k1: float = 1.5, b: float = 0.75) -> List[float]:
    n_docs = len(corpus)
    if n_docs == 0:
        return []
    avgdl = sum(len(doc) for doc in corpus) / n_docs
    df: Counter[str] = Counter()
    doc_freqs: List[Counter[str]] = []
    for doc in corpus:
        counts = Counter(doc)
        doc_freqs.append(counts)
        for term in counts:
            df[term] += 1

    scores = [0.0] * n_docs
    for q in query_tokens:
        if q not in df:
            continue
        idf = math.log(1.0 + (n_docs - df[q] + 0.5) / (df[q] + 0.5))
        for idx, counts in enumerate(doc_freqs):
            tf = counts.get(q, 0)
            if tf == 0:
                continue
            dl = len(corpus[idx])
            denom = tf + k1 * (1.0 - b + b * (dl / max(avgdl, 1.0)))
            scores[idx] += idf * ((tf * (k1 + 1.0)) / denom)
    return scores


_INDEX_CACHE: Dict[str, Dict[str, Any]] = {}
_INDEX_CACHE_LOCK = threading.Lock()


class KnowledgeRetriever:
    """Two-stage Hybrid RAG with fail-closed PII/Sensitivity Governance & version-currency scoring."""

    def __init__(
        self,
        root_dir: Path,
        *,
        index_dir: Optional[Path] = None,
        rerank_score_fn: Optional[Callable[[str, List[str]], List[float]]] = None,
    ) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.kb_cfg = load_rag_settings(self.root_dir)
        self._is_custom_index = index_dir is not None
        self.index_dir = Path(index_dir).resolve() if index_dir else resolve_rag_paths(self.root_dir)["index_dir"]
        self.chunks_file = self.index_dir / "chunks.json"
        self._rerank_score_fn = rerank_score_fn
        self.privacy = PrivacyGuard(self.root_dir)

    def _get_index_bundle(self) -> Dict[str, Any]:
        """Loads and caches chunks.json + pre-tokenized BM25 corpus keyed by file (mtime_ns, size)."""
        if not self.chunks_file.exists() and not self._is_custom_index:
            KnowledgeSyncService(self.root_dir).sync_once(force=False)
        if not self.chunks_file.exists():
            return {"records": [], "by_id": {}, "corpus": [], "bm25": None}

        stat = self.chunks_file.stat()
        sig = (stat.st_mtime_ns, stat.st_size)
        cache_key = str(self.chunks_file)

        with _INDEX_CACHE_LOCK:
            cached = _INDEX_CACHE.get(cache_key)
            if cached is not None and cached.get("sig") == sig:
                return cached

        records = json.loads(self.chunks_file.read_text(encoding="utf-8"))
        by_id = {r["chunk_id"]: r for r in records if isinstance(r, dict) and "chunk_id" in r}
        corpus = [_tokenize(f"{r.get('section_path', '')} {r.get('text', '')}") for r in records]
        bm25_obj = None
        if corpus:
            try:
                from rank_bm25 import BM25Okapi

                bm25_obj = BM25Okapi(corpus)
            except ImportError:
                bm25_obj = None

        bundle = {"sig": sig, "records": records, "by_id": by_id, "corpus": corpus, "bm25": bm25_obj}
        with _INDEX_CACHE_LOCK:
            _INDEX_CACHE[cache_key] = bundle
        return bundle

    def _ensure_index(self) -> List[Dict[str, Any]]:
        return list(self._get_index_bundle()["records"])

    def _sparse_candidates(
        self,
        records: List[Dict[str, Any]],
        query: str,
        top_n: int,
        *,
        allowed_ids: Optional[set[str]] = None,
        index_bundle: Optional[Dict[str, Any]] = None,
    ) -> List[tuple[str, float, Dict[str, Any]]]:
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []
        if index_bundle is not None and index_bundle.get("records") is not None and allowed_ids is not None:
            all_recs = index_bundle["records"]
            bm25 = index_bundle.get("bm25")
            if bm25 is not None and all_recs:
                raw_scores = [float(s) for s in bm25.get_scores(q_tokens)]
            else:
                raw_scores = _pure_python_bm25(index_bundle.get("corpus") or [], q_tokens)
            ranked = [
                (all_recs[idx]["chunk_id"], score, all_recs[idx])
                for idx, score in enumerate(raw_scores)
                if score > 0 and all_recs[idx].get("chunk_id") in allowed_ids
            ]
            ranked.sort(key=lambda item: (-item[1], item[0]))
            return ranked[:top_n]

        corpus = [_tokenize(f"{r.get('section_path', '')} {r.get('text', '')}") for r in records]
        try:
            from rank_bm25 import BM25Okapi

            bm25 = BM25Okapi(corpus)
            raw_scores = [float(s) for s in bm25.get_scores(q_tokens)]
        except ImportError:
            raw_scores = _pure_python_bm25(corpus, q_tokens)

        ranked = [(records[idx]["chunk_id"], score, records[idx]) for idx, score in enumerate(raw_scores) if score > 0]
        ranked.sort(key=lambda item: (-item[1], item[0]))
        return ranked[:top_n]

    def _dense_candidates(
        self,
        records: List[Dict[str, Any]],
        query: str,
        top_n: int,
        *,
        query_vector: Optional[List[float]] = None,
        lance_table: Optional[Any] = None,
    ) -> List[tuple[str, float, Dict[str, Any]]]:
        lance_path = self.index_dir / "lancedb"
        if lance_table is None and not lance_path.exists():
            return []
        by_id = {r["chunk_id"]: r for r in records}
        try:
            q_vec = query_vector
            if q_vec is None:
                model_name = self.kb_cfg.get("embeddings", {}).get("model_name", "BAAI/bge-small-en-v1.5")
                embedder = get_cached_embedder(model_name)
                if embedder is None:
                    return []
                q_vec = next(embedder.embed([query])).tolist()

            tbl = lance_table
            if tbl is None:
                import lancedb

                db = lancedb.connect(str(lance_path))
                tbl = db.open_table("kb_chunks")
            pull_n = min(max(top_n * 3, 40), max(tbl.count_rows(), len(records), 1))
            hits = tbl.search(q_vec).limit(pull_n).to_list()
            ranked: List[tuple[str, float, Dict[str, Any]]] = []
            for h in hits:
                cid = str(h.get("chunk_id") or "")
                rec = by_id.get(cid)
                if rec is None:
                    continue
                dist = float(h.get("_distance", 1.0))
                ranked.append((cid, 1.0 / (1.0 + max(dist, 0.0)), rec))
            ranked.sort(key=lambda item: (-item[1], item[0]))
            return ranked[:top_n]
        except Exception:
            return []

    def _score_and_rerank(
        self,
        query: str,
        records: List[Dict[str, Any]],
        *,
        top_k: int,
        use_reranker: Optional[bool] = None,
        canonical_multiplier: Optional[float] = None,
        allowed_ids: Optional[set[str]] = None,
        index_bundle: Optional[Dict[str, Any]] = None,
        query_vector: Optional[List[float]] = None,
        lance_table: Optional[Any] = None,
    ) -> List[RankedCandidate]:
        ret_cfg = self.kb_cfg.get("retrieval", {})
        rer_cfg = self.kb_cfg.get("reranker", {})
        dense_top_k = int(ret_cfg.get("dense_top_k", 30))
        sparse_top_k = int(ret_cfg.get("sparse_top_k", 30))
        rrf_k = int(ret_cfg.get("rrf_k", 60))
        fusion_mode = str(ret_cfg.get("fusion", "rrf")).lower()
        rerank_pool = max(top_k * 3, int(rer_cfg.get("top_n_candidates", 20)))

        dense_list = (
            self._dense_candidates(
                records,
                query,
                dense_top_k,
                query_vector=query_vector,
                lance_table=lance_table,
            )
            if dense_top_k > 0
            else []
        )
        sparse_list = (
            self._sparse_candidates(
                records,
                query,
                sparse_top_k,
                allowed_ids=allowed_ids,
                index_bundle=index_bundle,
            )
            if sparse_top_k > 0
            else []
        )
        if not dense_list and not sparse_list:
            sparse_list = [(r["chunk_id"], 0.0, r) for r in records[:top_k]]

        pools: Dict[str, List[tuple[str, float, Dict[str, Any]]]] = {}
        if dense_list:
            pools["dense"] = dense_list
        if sparse_list:
            pools["sparse"] = sparse_list

        if fusion_mode == "relative_score":
            fused = relative_score_fusion(
                pools,
                top_k=rerank_pool,
                weights={"dense": float(ret_cfg.get("vector_weight", 0.6)), "sparse": float(ret_cfg.get("bm25_weight", 0.4))},
            )
        else:
            fused = reciprocal_rank_fusion(pools, top_k=rerank_pool, k=rrf_k)

        mult = (
            float(canonical_multiplier)
            if canonical_multiplier is not None
            else (1.0 if self._is_custom_index else float(ret_cfg.get("canonical_multiplier", 1.35)))
        )
        old_mult = 1.0 if self._is_custom_index else float(ret_cfg.get("older_version_multiplier", 0.55))
        rerank_enabled = bool(rer_cfg.get("enabled", True)) if use_reranker is None else bool(use_reranker)
        reranker = LocalCrossEncoderReranker(
            model_name=str(rer_cfg.get("model", "Xenova/ms-marco-MiniLM-L-6-v2")),
            enabled=rerank_enabled,
            batch_size=int(rer_cfg.get("batch_size", 16)),
            include_section=bool(rer_cfg.get("include_section", True)),
            score_fn=self._rerank_score_fn,
        )
        return reranker.rerank(
            query,
            fused,
            top_n=max(top_k * 2, top_k),
            canonical_multiplier=mult,
            older_version_multiplier=old_mult,
            recency_half_life_days=float(ret_cfg.get("recency_half_life_days", 365.0)),
            recency_min_weight=1.0 if self._is_custom_index else float(ret_cfg.get("recency_min_weight", 0.72)),
        )

    def _prepare_governed_pool(
        self,
        *,
        include_superseded: bool = False,
        consumer_profile: Optional[str] = None,
    ) -> tuple[Dict[str, Any], List[Dict[str, Any]], set[str], GovernanceAudit]:
        bundle = self._get_index_bundle()
        all_records = bundle["records"]
        active_records = (
            all_records
            if include_superseded
            else [r for r in all_records if str(r.get("lifecycle_status") or "active").lower() != "superseded"]
        )
        if self._is_custom_index and consumer_profile is None:
            records, audit = self.privacy.filter_candidates(active_records, consumer_profile="internal_qualification")
        else:
            records, audit = self.privacy.filter_candidates(active_records, consumer_profile=consumer_profile)
        allowed_ids = {str(r.get("chunk_id") or "") for r in records}
        return bundle, records, allowed_ids, audit

    def _retrieve_ranked_with_audit(
        self,
        query: str,
        *,
        top_k: int,
        use_reranker: Optional[bool] = None,
        canonical_multiplier: Optional[float] = None,
        include_superseded: bool = False,
        consumer_profile: Optional[str] = None,
    ) -> tuple[List[RankedCandidate], GovernanceAudit]:
        bundle, records, allowed_ids, audit = self._prepare_governed_pool(
            include_superseded=include_superseded,
            consumer_profile=consumer_profile,
        )
        if not records or not query.strip():
            return [], audit
        ranked = self._score_and_rerank(
            query,
            records,
            top_k=top_k,
            use_reranker=use_reranker,
            canonical_multiplier=canonical_multiplier,
            allowed_ids=allowed_ids,
            index_bundle=bundle,
        )
        return ranked, audit

    def _retrieve_ranked(
        self,
        query: str,
        *,
        top_k: int,
        use_reranker: Optional[bool] = None,
        canonical_multiplier: Optional[float] = None,
        include_superseded: bool = False,
        consumer_profile: Optional[str] = None,
    ) -> List[RankedCandidate]:
        ranked, _ = self._retrieve_ranked_with_audit(
            query,
            top_k=top_k,
            use_reranker=use_reranker,
            canonical_multiplier=canonical_multiplier,
            include_superseded=include_superseded,
            consumer_profile=consumer_profile,
        )
        return ranked

    @staticmethod
    def _to_cited_evidence(cand: RankedCandidate) -> CitedEvidence:
        rec = cand.record
        return CitedEvidence(
            source_file=str(rec["source_file"]),
            section_path=str(rec.get("section_path", "General")),
            page_or_row=str(rec.get("page_or_row", "N/A")),
            snippet=str(rec.get("text") or "")[:600],
            score=round(float(cand.final_score), 4),
            doc_date=rec.get("doc_date") or None,
            doc_version=rec.get("doc_version") or None,
            lifecycle_status=str(rec.get("lifecycle_status") or "active"),
            is_canonical=bool(rec.get("is_canonical", False)),
            sensitivity_tier=str(rec.get("sensitivity_tier") or "public_proposal_safe"),
            is_older_version=bool(rec.get("is_older_version", False)),
            document_id=rec.get("document_id") or None,
            redacted=bool(rec.get("redacted", False)),
        )

    def _assemble_response(
        self,
        ranked: List[RankedCandidate],
        audit: GovernanceAudit,
        *,
        k: int,
        max_tokens: Optional[int],
        citation_prefix: str,
        consumer_profile: Optional[str],
    ) -> Dict[str, Any]:
        if not ranked:
            return {"context": "", "evidence": [], "token_count": 0, "dropped": [], "governance": audit.model_dump()}

        ctx_cfg = self.kb_cfg.get("context", {})
        builder = ContextBuilder(
            max_tokens=max_tokens or int(ctx_cfg.get("max_context_tokens", 3500)),
            dedup_threshold=float(ctx_cfg.get("dedup_threshold", 0.85)),
            ordering=str(ctx_cfg.get("ordering", "grouped")),  # type: ignore[arg-type]
            citation_prefix=citation_prefix,
        )
        assembly: ContextAssembly = builder.build(ranked, max_items=k)
        eff_profile = "internal_qualification" if (self._is_custom_index and consumer_profile is None) else consumer_profile
        safe_context = self.privacy.scrub_output(assembly.formatted_text, consumer_profile=eff_profile)
        return {
            "context": safe_context,
            "evidence": [self._to_cited_evidence(c) for c in assembly.selected],
            "token_count": assembly.token_count,
            "dropped": assembly.dropped,
            "governance": audit.model_dump(),
        }

    def retrieve_context(
        self,
        query: str,
        *,
        top_k: Optional[int] = None,
        max_tokens: Optional[int] = None,
        citation_prefix: str = "source",
        use_reranker: Optional[bool] = None,
        canonical_multiplier: Optional[float] = None,
        consumer_profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Retrieves deduplicated, sensitivity-filtered context + structured CitedEvidence."""
        ret_cfg = self.kb_cfg.get("retrieval", {})
        k = top_k or int(ret_cfg.get("default_top_k", 6))

        ranked, audit = self._retrieve_ranked_with_audit(
            query,
            top_k=k,
            use_reranker=use_reranker,
            canonical_multiplier=canonical_multiplier,
            consumer_profile=consumer_profile,
        )
        return self._assemble_response(
            ranked,
            audit,
            k=k,
            max_tokens=max_tokens,
            citation_prefix=citation_prefix,
            consumer_profile=consumer_profile,
        )

    def retrieve_batch(
        self,
        queries: Dict[str, str],
        *,
        top_k: Optional[int] = None,
        max_tokens: Optional[int] = None,
        citation_prefix: str = "source",
        use_reranker: Optional[bool] = None,
        canonical_multiplier: Optional[float] = None,
        consumer_profile: Optional[str] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Executes multiple named RAG queries with 1 privacy pass, 1 cached BM25, and 1 batched ONNX embedding call."""
        ret_cfg = self.kb_cfg.get("retrieval", {})
        k = top_k or int(ret_cfg.get("default_top_k", 6))
        bundle, records, allowed_ids, audit = self._prepare_governed_pool(consumer_profile=consumer_profile)

        empty_res = {"context": "", "evidence": [], "token_count": 0, "dropped": [], "governance": audit.model_dump()}
        if not records or not queries:
            return {name: dict(empty_res) for name in queries}

        non_empty = [(name, str(q).strip()) for name, q in queries.items() if str(q).strip()]
        vectors: Dict[str, List[float]] = {}
        lance_table: Optional[Any] = None
        lance_path = self.index_dir / "lancedb"
        if non_empty and lance_path.exists():
            try:
                model_name = self.kb_cfg.get("embeddings", {}).get("model_name", "BAAI/bge-small-en-v1.5")
                embedder = get_cached_embedder(model_name)
                if embedder is not None:
                    embedded = list(embedder.embed([q for _, q in non_empty]))
                    for (name, _), vec in zip(non_empty, embedded):
                        vectors[name] = vec.tolist()
                    import lancedb

                    lance_table = lancedb.connect(str(lance_path)).open_table("kb_chunks")
            except Exception:
                pass

        out: Dict[str, Dict[str, Any]] = {}
        for name, raw_q in queries.items():
            q_str = str(raw_q).strip()
            if not q_str:
                out[name] = dict(empty_res)
                continue
            ranked = self._score_and_rerank(
                q_str,
                records,
                top_k=k,
                use_reranker=use_reranker,
                canonical_multiplier=canonical_multiplier,
                allowed_ids=allowed_ids,
                index_bundle=bundle,
                query_vector=vectors.get(name),
                lance_table=lance_table,
            )
            out[name] = self._assemble_response(
                ranked,
                audit,
                k=k,
                max_tokens=max_tokens,
                citation_prefix=citation_prefix,
                consumer_profile=consumer_profile,
            )
        return out

    def search(
        self,
        query: str,
        top_k: Optional[int] = None,
        *,
        use_reranker: Optional[bool] = None,
        consumer_profile: Optional[str] = None,
    ) -> List[CitedEvidence]:
        return self.retrieve_context(query, top_k=top_k, use_reranker=use_reranker, consumer_profile=consumer_profile)["evidence"]

    def query(self, query: str, top_k: Optional[int] = None, *, consumer_profile: Optional[str] = None) -> List[CitedEvidence]:
        return self.search(query=query, top_k=top_k, consumer_profile=consumer_profile)
