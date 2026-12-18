"""Step 2: requirement -> company evidence (`proposal/matrix.json`). No AI: Gate 1 verdicts plus external search.

support: supported (Gate 1 GREEN) | partial (Gate 1 YELLOW, or company cards found) | gap (Gate 1 RED, or nothing found)
         | bid_action (prices, forms, submission: the bid team handles it) | n/a (marked not applicable)"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.proposal.retrieval import company_cards
from engines.proposal.store import Store, config, now_iso

GATE1_SUPPORT = {"GREEN": "supported", "YELLOW": "partial", "RED": "gap"}


def map_requirements(workspace: Path, knowledge, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = cfg or config()
    store = Store(workspace)
    package = store.need("rfp_package.json", "Mapping")
    per_req = int(cfg["retrieval"]["cards_per_requirement"])
    rows: List[Dict[str, Any]] = []
    for req in package["requirements"]:
        if req.get("not_applicable"):
            rows.append({"requirement_id": req["id"], "support": "n/a", "cards": []})
            continue
        if req["type"] in cfg["bid_action_types"]:
            rows.append({"requirement_id": req["id"], "support": "bid_action", "cards": []})
            continue
        cards = [{"id": c["id"], "score": c["score"]} for c in company_cards(knowledge, req["text"], per_req)]
        support = GATE1_SUPPORT.get(str(req.get("gate1_status") or "").upper()) or ("partial" if cards else "gap")
        rows.append({"requirement_id": req["id"], "support": support, "cards": cards})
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
             "| ID | Type | Priority | Requirement | Pages | Support | Company evidence |",
             "|---|---|---|---|---|---|---|"]
    for req in package["requirements"]:
        row = by_id.get(req["id"], {})
        text = req["text"].replace("|", "/").replace("\n", " ")
        lines.append(f"| {req['id']} | {req['type']} | {req['priority']} | {text} | {', '.join(req.get('pages') or [])} "
                     f"| {row.get('support', '')} | {', '.join(c['id'] for c in row.get('cards', []))} |")
    return "\n".join(lines) + "\n"
