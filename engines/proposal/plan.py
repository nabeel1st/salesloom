"""Step 3: the proposal plan (`proposal/plan.json`) and the bid inputs (`proposal/bid_inputs.json`), approved at Gate 2.

The outline follows the RFP when it prescribes one, otherwise a template from config. The AI proposes section goals,
requirement assignments, win themes and a brief; code makes sure every mandatory requirement lands in a section."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.proposal import progress
from engines.proposal.citations import Citations, clean_brief, requirement_citations
from engines.proposal.retrieval import PROFILE
from engines.proposal.store import Ai, Store, config, normalize, now_iso, overlap, prompt

KINDS = ("written", "compliance_table", "price_table", "diagrams")
AI_KINDS = ("written", "diagrams")   # sections the AI writes; the others are built by code from data
WRITTEN_TYPES = ("eligibility", "technical", "functional", "sla", "deliverable", "staffing", "legal", "evaluation")

EMPTY_INPUTS: Dict[str, Any] = {
    "pricing": {"currency": "PKR", "lines": [], "notes": ""},
    "timeline": {"start": "", "milestones": []},
    "team": [],
    "solution": [],
    "commitments": {"sla": "", "warranty": "", "support_model": ""},
    "assumptions": [],
    "deviations": [],
    "answers": {},
    "deferred": {},
}


def section_number(section: Dict[str, Any], plan: Dict[str, Any]) -> int:
    """The section's number in its document, as the exported file numbers it (0 when it is not in the plan)."""
    own = [s["id"] for s in plan["sections"] if s["document"] == section["document"]]
    return own.index(section["id"]) + 1 if section["id"] in own else 0


def _document_set(package: Dict[str, Any]) -> List[Dict[str, str]]:
    titles = " ".join(normalize(d.get("title", "")) for d in package["submission"]["documents"])
    method = normalize(" ".join(str(v) for v in package["tender"].values()))
    if ("technical" in titles and "financial" in titles) or "twoenvelope" in method:
        return [{"id": "technical", "title": "Technical Proposal"}, {"id": "financial", "title": "Financial Proposal"}]
    return [{"id": "single", "title": "Proposal"}]


def _outline(package: Dict[str, Any], documents: List[Dict[str, str]], cfg: Dict[str, Any]) -> tuple[List[Dict[str, Any]], bool]:
    sections: List[Dict[str, Any]] = []
    prescribed_any = False
    prescribed = package["submission"]["prescribed_outline"]
    for doc in documents:
        template = cfg["templates"][doc["id"]]
        own = [p for p in prescribed if doc["id"] == "single" or doc["id"] in normalize(p.get("document", ""))
               or (doc["id"] == "technical" and not p.get("document"))]
        if doc["id"] != "financial" and len(own) >= 3:
            prescribed_any = True
            items = [{"title": p["title"], "kind": "written", "goal": f"As prescribed by the RFP ({p.get('page') or ''})"}
                     for p in own]
            items += [s for s in template["sections"] if s["kind"] != "written"]
        else:
            items = template["sections"]
        prefix = doc["id"][0].upper()
        for order, item in enumerate(items, start=1):
            sections.append({"id": f"{prefix}{order:02d}", "document": doc["id"], "order": order, "title": item["title"],
                             "kind": item["kind"], "goal": item.get("goal", ""), "requirement_ids": [],
                             "pinned_cards": [], "excluded_cards": [], "word_limit": None})
    return sections, prescribed_any


def _plan_prompt(package: Dict[str, Any], matrix: Dict[str, Any], sections: List[Dict[str, Any]], company: str) -> str:
    support = {r["requirement_id"]: r["support"] for r in matrix["rows"]}
    cites = requirement_citations(package)
    reqs = [{"id": r["id"], "type": r["type"], "priority": r["priority"], "text": r["text"][:300], "support": support.get(r["id"]),
             "rfp_reference": cites.get(r["id"])}
            for r in package["requirements"] if support.get(r["id"]) not in ("n/a", "bid_action")]
    outline = [{"id": s["id"], "document": s["document"], "title": s["title"], "kind": s["kind"], "goal": s["goal"]}
               for s in sections]
    return "\n\n".join([
        "## Tender\n" + json.dumps(package["tender"], ensure_ascii=False),
        "## Outline (fixed)\n" + json.dumps(outline, ensure_ascii=False),
        "## Requirements\n" + json.dumps(reqs, ensure_ascii=False),
        "## Evaluation criteria\n" + json.dumps(package["evaluation"], ensure_ascii=False),
        "## Company (external view)\n" + company,
    ])


def _assign_leftovers(package: Dict[str, Any], matrix: Dict[str, Any], sections: List[Dict[str, Any]]) -> None:
    """Every mandatory requirement a written section can answer gets at least one section."""
    support = {r["requirement_id"]: r["support"] for r in matrix["rows"]}
    written = [s for s in sections if s["kind"] == "written"]
    if not written:
        return
    assigned = {rid for s in written for rid in s["requirement_ids"]}
    fallback = next((s for s in written if "solution" in s["title"].lower()), written[min(1, len(written) - 1)])
    for req in package["requirements"]:
        if req["id"] in assigned or req["priority"] == "desirable" or support.get(req["id"]) in ("n/a", "bid_action"):
            continue
        best = max(written, key=lambda s: overlap(req["text"], s["title"] + " " + s["goal"]))
        target = best if overlap(req["text"], best["title"] + " " + best["goal"]) > 0 else fallback
        target["requirement_ids"].append(req["id"])


def _inputs_needed(package: Dict[str, Any], matrix: Dict[str, Any], sections: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    types = {r["type"] for r in package["requirements"] if not r.get("not_applicable")}
    needed = []
    if any(s["kind"] == "price_table" for s in sections):
        # Not required at Gate 2: the proposal is drafted first; an empty price schedule still blocks export.
        needed.append({"id": "pricing", "kind": "pricing", "required": False,
                       "question": "Enter the price schedule (item, unit, quantity, unit price, tax). Totals are calculated."})
    needed.append({"id": "timeline", "kind": "timeline", "required": False,
                   "question": "Confirm the delivery start and milestones (otherwise the plan's proposed timeline is used)."})
    if "staffing" in types:
        needed.append({"id": "team", "kind": "team", "required": False,
                       "question": "Name the roles (and staff, if allowed) you will assign to this bid."})
    if types & {"technical", "functional"}:
        needed.append({"id": "solution", "kind": "solution", "required": False,
                       "question": "List the products/OEMs/models you will offer, if this is a supply bid."})
    if "sla" in types:
        needed.append({"id": "commitments", "kind": "commitments", "required": False,
                       "question": "Confirm service levels, warranty and support model."})
    reqs = {r["id"]: r for r in package["requirements"]}
    for row in matrix["rows"]:
        req = reqs.get(row["requirement_id"])
        if not req or req["priority"] == "desirable":
            continue
        if row.get("needs") == "proof":  # an eligibility requirement about the bidder, not confirmed at Gate 1
            needed.append({"id": f"proof:{req['id']}", "kind": "proof", "required": False, "requirement_id": req["id"],
                           "question": f"Attach proof: {req['text'][:200]}"})
        elif row.get("needs") == "attachment":
            needed.append({"id": f"attachment:{req['id']}", "kind": "attachment", "required": False,
                           "requirement_id": req["id"], "question": f"Prepare and attach: {req['text'][:200]}"})
        elif row["support"] == "gap":
            needed.append({"id": f"answer:{req['id']}", "kind": "answer", "required": False, "requirement_id": req["id"],
                           "question": f"No company evidence found. How will we meet: {req['text'][:200]}"})
    return needed


def make_plan(workspace: Path, knowledge, ai: Optional[Ai] = None, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = cfg or config()
    store = Store(workspace)
    package = store.need("rfp_package.json", "Planning")
    matrix = store.need("matrix.json", "Planning")
    documents = _document_set(package)
    sections, prescribed = _outline(package, documents, cfg)
    company = knowledge.summary(PROFILE) if knowledge else "(company knowledge not built)"

    ai = ai or Ai(cfg=cfg)
    progress.step(workspace, "plan", 0, 1)
    proposal = ai.json("plan", prompt("plan"), _plan_prompt(package, matrix, sections, company))
    progress.step(workspace, "plan", 1, 1)
    valid_ids = {r["id"] for r in package["requirements"]}
    proposed = {s.get("id"): s for s in proposal.get("sections") or [] if isinstance(s, dict)}
    for section in sections:
        got = proposed.get(section["id"]) or {}
        if section["kind"] == "written":
            section["goal"] = str(got.get("goal") or section["goal"]).strip()
            section["requirement_ids"] = [r for r in dict.fromkeys(got.get("requirement_ids") or []) if r in valid_ids]
    _assign_leftovers(package, matrix, sections)

    brief = proposal.get("brief") if isinstance(proposal.get("brief"), dict) else {}
    # citations in the brief are resolved by code; the AI's own wording of them is never kept
    brief = clean_brief(brief, requirement_citations(package), Citations(package).best_match)
    plan = {
        "built_at": now_iso(), "approved": False, "prescribed": prescribed, "documents": documents, "sections": sections,
        "win_themes": [str(t) for t in proposal.get("win_themes") or []][:6],
        "brief": {"project_name": package["tender"].get("title"), "client": package["tender"].get("client"), **brief},
        "inputs_needed": _inputs_needed(package, matrix, sections),
        "knowledge_build": knowledge.manifest["signature"] if knowledge else None,
    }
    store.write("plan.json", plan)
    if store.read("bid_inputs.json") is None:
        store.write("bid_inputs.json", json.loads(json.dumps(EMPTY_INPUTS)))
    store.write_artifact("03_proposal_plan.md", render_plan(plan, package))
    return plan


def update_plan(workspace: Path, changes: Dict[str, Any]) -> Dict[str, Any]:
    """Human edits at Gate 2: sections (title, goal, order, requirements, pinned/excluded cards, word limit,
    adding/removing written sections), win themes and the brief. Editing un-approves the plan."""
    store = Store(workspace)
    plan = store.need("plan.json", "Editing the plan")
    package = store.need("rfp_package.json", "Editing the plan")
    valid_ids = {r["id"] for r in package["requirements"]}
    doc_ids = {d["id"] for d in plan["documents"]}
    if "sections" in changes:
        old = {s["id"]: s for s in plan["sections"]}
        sections = []
        for item in changes["sections"]:
            base = dict(old.get(item.get("id")) or {"kind": "written", "pinned_cards": [], "excluded_cards": [], "word_limit": None})
            base.update({k: item[k] for k in ("title", "goal", "document", "requirement_ids", "pinned_cards",
                                               "excluded_cards", "word_limit", "kind") if k in item})
            if base.get("kind") not in KINDS or base.get("document") not in doc_ids or not str(base.get("title") or "").strip():
                raise ValueError(f"Invalid section: {item}")
            unknown = set(base.get("requirement_ids") or []) - valid_ids
            if unknown:
                raise ValueError(f"Unknown requirement ids: {sorted(unknown)}")
            base["id"] = item.get("id") if item.get("id") in old else _new_id(base["document"], old, sections)
            sections.append(base)
        for order, section in enumerate(sections, start=1):
            section["order"] = order
        plan["sections"] = sections
    if "win_themes" in changes:
        plan["win_themes"] = [str(t) for t in changes["win_themes"]]
    if "brief" in changes:
        if not isinstance(changes["brief"], dict):
            raise ValueError("brief must be an object")
        plan["brief"] = {**plan["brief"], **changes["brief"]}
        _mark_stale(store, plan)
    plan["approved"] = False
    plan["edited_at"] = now_iso()
    store.write("plan.json", plan)
    store.write_artifact("03_proposal_plan.md", render_plan(plan, package))
    return plan


def _new_id(document: str, old: Dict[str, Any], new: List[Dict[str, Any]]) -> str:
    taken = set(old) | {s["id"] for s in new}
    n = 1
    while f"{document[0].upper()}{n:02d}" in taken:
        n += 1
    return f"{document[0].upper()}{n:02d}"


def _mark_stale(store: Store, plan: Dict[str, Any]) -> None:
    """A changed brief makes written sections out of date."""
    for section in store.sections(plan):
        if section.get("kind") in AI_KINDS and section.get("state") in ("draft", "approved", "edited"):
            section["state"] = "stale"
            store.save_section(section, author="system", reason="brief changed")


def save_inputs(workspace: Path, inputs: Dict[str, Any]) -> Dict[str, Any]:
    store = Store(workspace)
    merged = {**json.loads(json.dumps(EMPTY_INPUTS)), **(store.read("bid_inputs.json") or {}), **inputs}
    for line in merged["pricing"].get("lines") or []:
        for key in ("qty", "unit_price"):
            try:
                line[key] = float(line.get(key) or 0)
            except (TypeError, ValueError):
                raise ValueError(f"Price line '{line.get('item')}': {key} must be a number") from None
        line["tax_rate"] = float(line.get("tax_rate") or 0)
        if not str(line.get("item") or "").strip():
            raise ValueError("Every price line needs an item description")
    store.write("bid_inputs.json", merged)
    return merged


def missing_inputs(plan: Dict[str, Any], inputs: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Required inputs that are neither filled in nor deferred with a reason."""
    missing = []
    for need in plan.get("inputs_needed") or []:
        if not need.get("required") or str((inputs.get("deferred") or {}).get(need["id"]) or "").strip():
            continue
        filled = bool(inputs["pricing"]["lines"]) if need["kind"] == "pricing" else bool(inputs.get(need["kind"]))
        if not filled:
            missing.append(need)
    return missing


def _brief_value(value: Any) -> str:
    """Brief values may be text, lists of text, lists of objects (key decisions, commitments, dependencies) or an object."""
    if isinstance(value, dict):
        return "; ".join(f"{k}: {v}" for k, v in value.items())
    if isinstance(value, list):
        return "; ".join(" · ".join(str(x) for x in item.values() if x) if isinstance(item, dict) else str(item)
                         for item in value)
    return str(value)


def render_plan(plan: Dict[str, Any], package: Dict[str, Any]) -> str:
    reqs = {r["id"]: r for r in package["requirements"]}
    lines = [f"# Proposal Plan: {plan['brief'].get('project_name') or ''}", "",
             f"Status: {'approved' if plan['approved'] else 'draft (approve at Gate 2)'}"
             + (" · outline prescribed by the RFP" if plan["prescribed"] else " · template outline"), ""]
    if plan["win_themes"]:
        lines += ["## Win themes"] + [f"- {t}" for t in plan["win_themes"]] + [""]
    lines += ["## Brief"] + [f"- **{k.replace('_', ' ')}**: {_brief_value(v)}" for k, v in plan["brief"].items() if v] + [""]
    for doc in plan["documents"]:
        lines.append(f"## {doc['title']}")
        for s in (s for s in plan["sections"] if s["document"] == doc["id"]):
            lines.append(f"### {s['order']}. {s['title']} ({s['kind']})")
            if s["goal"]:
                lines.append(s["goal"])
            lines += [f"- {rid}: {reqs[rid]['text'][:160]}" for rid in s["requirement_ids"] if rid in reqs]
            lines.append("")
    if plan["inputs_needed"]:
        lines += ["## Inputs needed from the bid team"] + [
            f"- {'**required** ' if n['required'] else ''}{n['question']}" for n in plan["inputs_needed"]]
    return "\n".join(lines) + "\n"
