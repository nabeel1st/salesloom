"""Retrieval for proposals: the per-bid RFP index and company evidence from the knowledge EXTERNAL view.

Three stores, each for one job:
- RFP index (per bid, `proposal/rfp_index/`): what the client said, as passages with page labels.
- Company index (Module 1 external build): cards the proposal may cite.
- Facts register (Module 1): yes/no and number questions; Gate 1 already ran it, its verdicts travel with the requirements.
Nothing here ever reads the internal or restricted company views."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.proposal.store import Store

PROFILE = "external"


def _search_settings() -> Dict[str, Any]:
    from engines.knowledge.pack import config as knowledge_config

    return knowledge_config()["search"]


def build_rfp_index(workspace: Path, package: Dict[str, Any], chunk_chars: int):
    from server.shared.search import SearchIndex

    docs: List[Dict[str, Any]] = []
    for page in package["pages"]:
        text = page["text"]
        for start in range(0, len(text), chunk_chars):
            piece = text[start:start + chunk_chars].strip()
            if len(piece) > 40:
                docs.append({"id": f"rfp:{page['label']}#{start // chunk_chars + 1}", "page": page["label"], "text": piece})
    index = SearchIndex.build(docs, model=_search_settings().get("model"))
    index.save(Store(workspace).path("rfp_index"))
    return index


def load_rfp_index(workspace: Path):
    from server.shared.search import SearchIndex

    folder = Store(workspace).path("rfp_index")
    return SearchIndex.load(folder) if (folder / "docs.json").is_file() else None


def rfp_passages(index, query: str, top_k: int) -> List[Dict[str, Any]]:
    if index is None or top_k <= 0 or not query.strip():
        return []
    s = _search_settings()
    hits = index.search(query, top_k=top_k, dense_floor=s["dense_floor"], bm25_floor=s["bm25_floor"], rrf_k=s["rrf_k"])
    return [{"page": h["page"], "text": h["text"]} for h in hits["results"]]


def company_cards(knowledge, query: str, top_k: int) -> List[Dict[str, Any]]:
    """External cards for a query: [{id, text, score}]. Empty when nothing clears the relevance floor."""
    if knowledge is None or top_k <= 0 or not query.strip():
        return []
    hits = knowledge.search(query[:600], PROFILE, top_k=top_k)["results"]
    return [{"id": h["id"], "text": h["text"], "score": h.get("rerank") if h.get("rerank") is not None else h.get("score")}
            for h in hits]


def card_text(knowledge, card_id: str) -> Optional[str]:
    """The external text of one card (None when the card is not in the external view)."""
    if knowledge is None:
        return None
    card = knowledge.card(card_id, PROFILE)
    if card is None:
        return None
    return card["title"] + "\n" + "\n".join(f"{k}: {v}" for k, v in card.get("fields", {}).items())


def pack_evidence(candidates: List[Dict[str, Any]], budget_tokens: int) -> List[Dict[str, Any]]:
    """Best-first, whole cards only, within the token budget (about 4 characters per token)."""
    best: Dict[str, Dict[str, Any]] = {}
    for card in candidates:
        if card["id"] not in best or (card.get("score") or 0) > (best[card["id"]].get("score") or 0):
            best[card["id"]] = card
    chosen, used = [], 0
    pinned = [c for c in best.values() if c.get("pinned")]
    ranked = pinned + sorted((c for c in best.values() if not c.get("pinned")), key=lambda c: -(c.get("score") or 0))
    for card in ranked:
        cost = len(card["text"]) // 4 + 10
        if used + cost > budget_tokens and not card.get("pinned"):
            continue
        chosen.append(card)
        used += cost
    return chosen
