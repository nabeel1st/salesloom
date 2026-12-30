"""Step 2: requirement -> company evidence (`proposal/matrix.json`). No AI: Gate 1 verdicts plus external search.

support: supported (Gate 1 GREEN) | partial (Gate 1 YELLOW, or company cards found) | gap (Gate 1 RED, or nothing found)
         | bid_action (prices, forms, submission: the bid team handles it) | n/a (marked not applicable)
needs:   proof (an eligibility requirement about the bidder, not yet confirmed: proof must be attached)
         | attachment (a mandatory submission document or form) | null (scope: answered in the text as a commitment)"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.proposal.retrieval import company_cards
from engines.proposal.store import Store, config, now_iso

GATE1_SUPPORT = {"GREEN": "supported", "YELLOW": "partial", "RED": "gap"}
ATTACHMENT_TYPES = ("submission", "form")


def need_of(req: Dict[str, Any], support: str) -> Optional[str]:
    """What a requirement needs from the bid team before submission. Only eligibility tests of the bidder need proof
    (Gate 1 decides which: `gate1_gate`); scope, technical and commercial items are answered in the text and never flagged."""
    if req.get("not_applicable") or req.get("priority") != "mandatory":
        return None
    if req["type"] in ATTACHMENT_TYPES:
        return "attachment"
    if req.get("source") == "gate1":
        return "proof" if req.get("gate1_gate") and str(req.get("gate1_status") or "").upper() != "GREEN" else None
    return "proof" if req["type"] == "eligibility" and support != "supported" else None


def map_requirements(workspace: Path, knowledge, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = cfg or config()
    store = Store(workspace)
    package = store.need("rfp_package.json", "Mapping")
    per_req = int(cfg["retrieval"]["cards_per_requirement"])
    bid_actions = set(cfg["bid_action_types"])

    def _map_one(req: Dict[str, Any]) -> Dict[str, Any]:
        if req.get("not_applicable"):
            return {"requirement_id": req["id"], "support": "n/a", "cards": []}
        if req["type"] in bid_actions:
            return {"requirement_id": req["id"], "support": "bid_action", "cards": [],
                    "needs": need_of(req, "bid_action")}
        cards = [{"id": c["id"], "score": c["score"]} for c in company_cards(knowledge, req["text"], per_req)]
        support = GATE1_SUPPORT.get(str(req.get("gate1_status") or "").upper()) or ("partial" if cards else "gap")
        return {"requirement_id": req["id"], "support": support, "cards": cards, "needs": need_of(req, support)}

    reqs_list = package["requirements"]
    workers = max(1, min(4, len(reqs_list) or 1)) if knowledge is not None else 1
    if workers == 1:
        rows: List[Dict[str, Any]] = [_map_one(req) for req in reqs_list]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(_map_one, reqs_list))
    matrix = {"built_at": now_iso(), "knowledge_build": knowledge.manifest["signature"] if knowledge else None,
              "rows": rows}
    store.write("matrix.json", matrix)
    store.write_artifact("02_compliance_matrix.md", render_matrix(package, matrix))
    return matrix


def render_matrix(package: Dict[str, Any], matrix: Dict[str, Any]) -> str:
    by_id = {r["requirement_id"]: r for r in matrix["rows"]}
    stats = package.get("stats", {})
    lines = [f"# Compliance Matrix: {package['tender'].get('title') or ''}", "",
             f"{len(package['requirements'])} requirements ({stats.get('gate1_requirements', 0)} from Gate 1, "
             f"{stats.get('extracted_requirements', 0)} extracted). {stats.get('dropped_unverified_quotes', 0)} extracted items "
             "were dropped because their quote is not in the RFP.", "",
             "| ID | Type | Priority | Requirement | Pages | Support | Needs | Company evidence |",
             "|---|---|---|---|---|---|---|---|"]
    for req in package["requirements"]:
        row = by_id.get(req["id"], {})
        text = req["text"].replace("|", "/").replace("\n", " ")
        lines.append(f"| {req['id']} | {req['type']} | {req['priority']} | {text} | {', '.join(req.get('pages') or [])} "
                     f"| {row.get('support', '')} | {row.get('needs') or ''} | {', '.join(c['id'] for c in row.get('cards', []))} |")
    return "\n".join(lines) + "\n"
