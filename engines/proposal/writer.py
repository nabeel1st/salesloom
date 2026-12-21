"""Step 4: writing sections (`proposal/sections/<id>.json`). One AI call per written section, from the section's evidence pack;
the price schedule and compliance matrix are built by code (the AI never writes prices)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.proposal import progress
from engines.proposal.citations import Citations, clean_brief, requirement_citations
from engines.proposal.tidy import Tidy, company_name
from engines.proposal.retrieval import (PROFILE, card_text, company_cards, load_rfp_index, pack_evidence, rfp_passages)
from engines.proposal.store import Ai, ProposalNotReady, Store, config, now_iso, prompt

KEEP_STATES = ("edited", "approved")


def _evidence(section: Dict[str, Any], reqs: List[Dict[str, Any]], matrix_rows: Dict[str, Dict[str, Any]], knowledge,
              cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    r = cfg["retrieval"]
    excluded = set(section.get("excluded_cards") or [])
    candidates: List[Dict[str, Any]] = []
    for card_id in section.get("pinned_cards") or []:
        text = card_text(knowledge, card_id)
        if text:
            candidates.append({"id": card_id, "text": text, "score": 1e9, "pinned": True})
    for req in reqs:
        for hit in (matrix_rows.get(req["id"]) or {}).get("cards", []):
            text = card_text(knowledge, hit["id"])
            if text:
                candidates.append({"id": hit["id"], "text": text, "score": hit.get("score") or 0})
        candidates += company_cards(knowledge, req["text"], int(r["cards_per_requirement"]))
    candidates += company_cards(knowledge, f"{section['title']}. {section['goal']}", int(r["cards_per_section"]))
    return pack_evidence([c for c in candidates if c["id"] not in excluded], int(r["evidence_tokens"]))


def _outline_for(section: Dict[str, Any], plan: Dict[str, Any]) -> List[str]:
    """The other sections, numbered as the exported document numbers them, so the writer can say "see Section 9"."""
    titles = {d["id"]: d["title"] for d in plan["documents"]}
    lines = []
    for doc in plan["documents"]:
        own = [s for s in plan["sections"] if s["document"] == doc["id"]]
        for number, other in enumerate(own, start=1):
            if other["id"] == section["id"]:
                continue
            lines.append(f"Section {number}. {other['title']}" if doc["id"] == section["document"]
                         else f"{titles[doc['id']]}: {other['title']}")
    return lines


def _section_number(section: Dict[str, Any], plan: Dict[str, Any]) -> int:
    own = [s["id"] for s in plan["sections"] if s["document"] == section["document"]]
    return own.index(section["id"]) + 1 if section["id"] in own else 0


def _section_prompt(section, plan, reqs, evidence, inputs, excerpts, others, instruction, brief=None) -> str:
    brief = plan["brief"] if brief is None else brief  # the brief with code-resolved citations (clean_brief)
    safe_inputs = {k: v for k, v in inputs.items() if k not in ("pricing", "deferred")}
    document = next((d["title"] for d in plan["documents"] if d["id"] == section["document"]), section["document"])
    parts = [
        f"## Section\nTitle: {section['title']}\nSection number: {_section_number(section, plan)}\nDocument: {document}"
        f"\nGoal: {section['goal']}" + (f"\nWord limit: {section['word_limit']}" if section.get("word_limit") else ""),
        "## Brief\n" + json.dumps(brief, ensure_ascii=False) + "\nWin themes: " + "; ".join(plan["win_themes"]),
        "## Requirements to answer\n" + (json.dumps([{"id": q["id"], "priority": q["priority"], "text": q["text"],
                                                       "rfp_quote": q.get("quote"), "rfp_reference": q.get("rfp_reference")}
                                                      for q in reqs],
                                                     ensure_ascii=False) if reqs else "(none: write to the goal)"),
        "## Company evidence\n" + ("\n\n".join(f"[{c['id']}]\n{c['text']}" for c in evidence)
                                   or "(no company evidence for this section: write recommended text only)"),
        "## Bid team inputs\n" + json.dumps(safe_inputs, ensure_ascii=False),
        "## RFP excerpts (each starts with its RFP reference in square brackets)\n<rfp>\n"
        + "\n\n".join(f"[{p.get('cite') or p['page']}] {p['text']}" for p in excerpts) + "\n</rfp>",
        "## Other sections\n" + "\n".join(others),
    ]
    if instruction:
        parts.append(f"## Reviewer instruction for this version\n{instruction}")
    return "\n\n".join(parts)


def price_table(inputs: Dict[str, Any]) -> str:
    pricing = inputs.get("pricing") or {}
    lines = pricing.get("lines") or []
    if not lines:
        return "[INPUT NEEDED: price schedule]\n"
    cur = pricing.get("currency") or ""
    rows = ["| # | Item | Unit | Qty | Unit price | Amount | Tax | Total |", "|---|---|---|---:|---:|---:|---:|---:|"]
    grand = 0.0
    for n, line in enumerate(lines, start=1):
        amount = float(line["qty"]) * float(line["unit_price"])
        tax = amount * float(line.get("tax_rate") or 0) / 100
        grand += amount + tax
        rows.append(f"| {n} | {line['item']} | {line.get('unit') or ''} | {line['qty']:g} | {line['unit_price']:,.2f} "
                    f"| {amount:,.2f} | {tax:,.2f} | {amount + tax:,.2f} |")
    rows.append(f"| | **Grand total ({cur})** | | | | | | **{grand:,.2f}** |")
    note = f"\n\n{pricing['notes']}" if pricing.get("notes") else ""
    return f"All amounts in {cur}.\n\n" + "\n".join(rows) + note + "\n"


def compliance_table(package: Dict[str, Any], matrix: Dict[str, Any], plan: Dict[str, Any], sections: List[Dict[str, Any]]) -> str:
    support = {r["requirement_id"]: r["support"] for r in matrix["rows"]}
    titles = {d["id"]: d["title"] for d in plan["documents"]}
    where_is: Dict[str, str] = {}  # section id -> "Section 4" (or "Financial Proposal, Section 2" across documents)
    for doc in plan["documents"]:
        for number, s in enumerate((s for s in plan["sections"] if s["document"] == doc["id"]), start=1):
            where_is[s["id"]] = f"Section {number}" if doc["id"] in ("technical", "single") else f"{titles[doc['id']]}, Section {number}"
    answered: Dict[str, List[str]] = {}
    for section in sections:
        for item in section.get("requirements_answered") or []:
            answered.setdefault(item["id"], []).append(where_is.get(section["id"], section.get("title") or section["id"]))
    cites = requirement_citations(package)
    rows = ["| No. | Requirement | RFP reference | Status | Response at |", "|---|---|---|---|---|"]
    number = 0
    for req in package["requirements"]:
        if req.get("not_applicable"):
            continue
        number += 1
        where = answered.get(req["id"])
        if where:
            status, response = "Complied", ", ".join(dict.fromkeys(where))
        elif support.get(req["id"]) == "bid_action":
            status, response = "Complied", "Bid submission documents"
        elif support.get(req["id"]) == "supported":
            status, response = "Complied", "Annexures (supporting documents)"
        else:
            status, response = "To be confirmed", "[INPUT NEEDED: confirm compliance]"
        text = req["text"].replace("|", "/").replace("\n", " ")
        cite = (cites.get(req["id"]) or ", ".join(req.get("pages") or [])).replace("|", "/")
        rows.append(f"| {number} | {text} | {cite} | {status} | {response} |")
    legend = ("The matrix records our response to every requirement of the RFP. \"Complied\" means unqualified compliance, "
              "answered where shown; \"To be confirmed\" items are completed before submission. Any qualification is stated "
              "where the requirement is answered.\n\n")
    return legend + "\n".join(rows) + "\n"


def write_sections(workspace: Path, knowledge, ai: Optional[Ai] = None, cfg: Optional[Dict[str, Any]] = None, *,
                   section_ids: Optional[List[str]] = None, instruction: str = "", author: str = "ai") -> List[Dict[str, Any]]:
    """Writes the plan's sections. Without `section_ids`: every section not edited or approved by a person.
    With `section_ids`: exactly those (regeneration), with an optional reviewer instruction."""
    cfg = cfg or config()
    store = Store(workspace)
    plan = store.need("plan.json", "Writing")
    if not plan.get("approved"):
        raise ProposalNotReady("Approve the plan at Gate 2 before writing sections.")
    package = store.need("rfp_package.json", "Writing")
    matrix = store.need("matrix.json", "Writing")
    inputs = store.read("bid_inputs.json") or {}
    reqs = {r["id"]: r for r in package["requirements"] if not r.get("not_applicable")}
    rows = {r["requirement_id"]: r for r in matrix["rows"]}
    unknown = set(section_ids or []) - {s["id"] for s in plan["sections"]}
    if unknown:
        raise KeyError(f"Unknown section ids: {sorted(unknown)}")

    targets = [s for s in plan["sections"] if (s["id"] in section_ids if section_ids else
                                               (store.section(s["id"]) or {}).get("state") not in KEEP_STATES)]
    rfp_index = load_rfp_index(workspace)
    citations = Citations(package)
    cites = requirement_citations(package)
    tidy = Tidy(package, plan, company_name(knowledge))
    brief = clean_brief(plan["brief"], cites, citations.best_match)  # an older plan may hold made-up citations
    ai = ai or Ai(cfg=cfg)
    system = prompt("write")
    tracker = progress.Tracker(workspace, "write", sum(1 for s in targets if s["kind"] == "written"))

    def write_one(section: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if section["kind"] != "written":
            return None  # price schedule and compliance matrix: built by code in refresh_code_sections
        try:
            return _write_one(section)
        finally:
            tracker.tick()

    def _write_one(section: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        base = {k: section[k] for k in ("id", "document", "title", "kind")}
        section_reqs = [{**reqs[r], "rfp_reference": cites.get(r)} for r in section["requirement_ids"] if r in reqs]
        evidence = _evidence(section, section_reqs, rows, knowledge, cfg)
        query = " ".join([section["title"], section["goal"]] + [q["text"][:120] for q in section_reqs[:4]])
        excerpts = [{**p, "cite": citations.for_passage(p["page"], p["text"])}
                    for p in rfp_passages(rfp_index, query, int(cfg["retrieval"]["rfp_excerpts"]))]
        user = _section_prompt(section, plan, section_reqs, evidence, inputs, excerpts, _outline_for(section, plan), instruction,
                               brief)
        result = ai.json("write", system, user)
        markdown = tidy.section(str(result.get("markdown") or "").strip())
        if knowledge is not None:
            markdown = knowledge.view(PROFILE).scrub_text(markdown)
        return {**base, "markdown": markdown,
                "claims": [c for c in result.get("claims") or [] if isinstance(c, dict)],
                "requirements_answered": [a for a in result.get("requirements_answered") or [] if isinstance(a, dict)],
                "recommended": [str(s) for s in result.get("recommended") or []],
                "inputs_needed": [i for i in result.get("inputs_needed") or [] if isinstance(i, dict)],
                "evidence": [{"id": c["id"], "score": c.get("score")} for c in evidence],
                "generation": {"model": ai.model("write"), "at": now_iso(), "instruction": instruction or None,
                               "prompt_hash": hashlib.sha256((system + user).encode("utf-8")).hexdigest()[:16]}}

    written = []
    for section in ai.map(write_one, targets):
        if section:
            section["state"] = "draft"
            written.append(store.save_section(section, author=author, reason="regenerated" if section_ids else "generated"))
    return written + refresh_code_sections(workspace, force_ids=section_ids or [])


def refresh_code_sections(workspace: Path, force_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Rebuilds the price schedule (from bid inputs) and the compliance matrix (from what written sections answer).
    A section a person edited is left alone unless it is in `force_ids`. Unchanged content is not re-saved."""
    store = Store(workspace)
    plan = store.need("plan.json", "Code-built sections")
    package = store.need("rfp_package.json", "Code-built sections")
    matrix = store.need("matrix.json", "Code-built sections")
    inputs = store.read("bid_inputs.json") or {}
    written = [s for s in store.sections(plan) if s.get("kind") == "written"]
    saved = []
    for section in plan["sections"]:
        if section["kind"] == "written":
            continue
        current = store.section(section["id"]) or {}
        if current.get("edited") and section["id"] not in (force_ids or []):
            continue
        markdown = price_table(inputs) if section["kind"] == "price_table" else compliance_table(package, matrix, plan, written)
        if current.get("markdown") == markdown and section["id"] not in (force_ids or []):
            continue
        saved.append(store.save_section({k: section[k] for k in ("id", "document", "title", "kind")} | {
            "markdown": markdown, "claims": [], "requirements_answered": [], "recommended": [], "inputs_needed": [],
            "evidence": [], "state": "draft"}, author="system", reason=f"{section['kind']} rebuilt"))
    return saved
