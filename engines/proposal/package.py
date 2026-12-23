"""Step 1: the RFP package (`proposal/rfp_package.json`), the only way Module 2 reads the RFP.

Built from the RFP text locked at Gate 1 (`artifacts/00_parsed_rfp.md`) and the Gate 1 report (`01_qualification.json`).
The AI lists requirements per chunk of pages; a requirement is kept only if its quote is found word for word in the RFP."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engines.proposal import progress
from engines.proposal.store import Ai, ProposalNotReady, Store, config, normalize, now_iso, overlap, prompt

ADDENDUM_MARK = "## Gate 1 Human Clarifications & Verified Proofs"
_DOC = re.compile(r"^##\s*\[Document\s+(\d+):\s*(.+?)\]\s*$")
_PAGE = re.compile(r"^\s*#*\s*\[(Page\s+\d+|Sheet[^\]]*)\]\s*$", re.I)

# Gate 1 category -> requirement type (matched as a substring; the first match wins; unknown -> eligibility).
GATE1_TYPES = {"technical": "technical", "security": "technical", "service": "sla", "statutory": "eligibility",
               "submission": "submission", "commercial": "financial", "financial": "eligibility",
               "experience": "eligibility", "certification": "eligibility", "registration": "eligibility",
               "oem": "eligibility", "authori": "eligibility", "legal": "legal", "staffing": "staffing"}


def split_pages(markdown: str) -> Tuple[List[Dict[str, Any]], str]:
    """The locked RFP text as pages [{label, doc, text}], plus the Gate 1 addendum (bid team remarks)."""
    body, _, addendum = markdown.partition(ADDENDUM_MARK)
    pages: List[Dict[str, Any]] = []
    doc_no, doc_name, label, lines = 1, "", "p.1", []
    multi = len(re.findall(r"(?m)^##\s*\[Document\s+\d+:", body)) > 1

    def flush() -> None:
        text = "\n".join(lines).strip()
        if not text:
            return
        if pages and pages[-1]["label"] == label and pages[-1]["doc"] == doc_no:  # preamble before "[Page 1]"
            pages[-1]["text"] += "\n" + text
        else:
            pages.append({"label": label, "doc": doc_no, "text": text})

    for line in body.splitlines():
        doc = _DOC.match(line)
        page = _PAGE.match(line)
        if doc:
            flush()
            lines = []
            doc_no, doc_name = int(doc.group(1)), doc.group(2).strip()
            label = f"{doc_name} p.1" if multi else "p.1"
        elif page:
            flush()
            lines = []
            ref = page.group(1).strip()
            short = "p." + ref.split()[1] if ref.lower().startswith("page") else ref
            label = f"{doc_name} {short}" if multi and doc_name else short
        else:
            lines.append(line)
    flush()
    return pages, addendum.strip()


def chunk_pages(pages: List[Dict[str, Any]], chunk_tokens: int) -> List[List[Dict[str, Any]]]:
    limit = chunk_tokens * 4
    chunks: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []
    size = 0
    for page in pages:
        pieces = [page] if len(page["text"]) <= limit else [
            {**page, "text": page["text"][i:i + limit]} for i in range(0, len(page["text"]), limit)]
        for piece in pieces:
            if current and size + len(piece["text"]) > limit:
                chunks.append(current)
                current, size = [], 0
            current.append(piece)
            size += len(piece["text"])
    if current:
        chunks.append(current)
    return chunks


def find_quote(quote: str, pages: List[Dict[str, Any]], hint: str = "") -> Optional[str]:
    """The label of the page that contains the quote (preferring `hint`), or None when it is not in the RFP."""
    needle = normalize(quote)
    if not needle:
        return None
    ordered = sorted(pages, key=lambda p: p["label"] != hint)
    return next((p["label"] for p in ordered if needle in p["_norm"]), None)


def _gate1_requirements(qualification: Dict[str, Any]) -> List[Dict[str, Any]]:
    from engines.qualifier.core.validator import gate_for

    found = []
    for item in qualification.get("requirements") or []:
        category = str(item.get("category") or "").lower()
        priority = str(item.get("priority") or "MANDATORY").lower()
        mandatory = not priority.startswith("desir")
        found.append({
            "id": item.get("req_id") or f"REQ-{len(found) + 1:02d}",
            "type": next((t for key, t in GATE1_TYPES.items() if key in category), "eligibility"),
            "priority": "mandatory" if mandatory else "desirable",
            "text": item.get("requirement_text") or "",
            "quote": None,
            "pages": [str(item.get("rfp_citation") or "").strip("[] ")] if item.get("rfp_citation") else [],
            "source": "gate1",
            "gate1_status": item.get("status"),
            "gate1_action": item.get("recommended_action") or item.get("gap_reason"),
            # an eligibility gate (a test of the bidder) needs proof in the bid; the same strict rule as Gate 1
            "gate1_gate": mandatory and gate_for(item.get("category"), item.get("gate")),
            "gate1_evidence": bool(item.get("company_evidence")),
        })
    return found


def _tender(qualification: Dict[str, Any]) -> Dict[str, Any]:
    facts = qualification.get("key_facts_and_figures") or {}
    snapshot = facts.get("opportunity_snapshot") or {}
    return {
        "title": qualification.get("project_title"),
        "client": qualification.get("client_name") or snapshot.get("procuring_agency"),
        "deadline": qualification.get("submission_deadline") or snapshot.get("submission_deadline"),
        "gate1_decision": qualification.get("recommendation"),
        **{k: v for k, v in snapshot.items() if isinstance(v, (str, int, float)) and v not in ("", None)},
    }


def _evaluation(qualification: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = (qualification.get("key_facts_and_figures") or {}).get("evaluation_criteria") or []
    return [{"id": f"EV-{i}", "criterion": r.get("criteria"), "marks": r.get("marks"), "requirement": r.get("requirement"),
             "pages": [str(r.get("rfp_citation") or "").strip("[] ")], "fit": r.get("fit_status")}
            for i, r in enumerate(rows, start=1) if r.get("criteria")]


def _extract(ai: Ai, chunk: List[Dict[str, Any]], cache_dir: Path) -> Dict[str, Any]:
    body = "\n".join(f'<page label="{p["label"]}">\n{p["text"]}\n</page>' for p in chunk)
    system = prompt("extract")
    key = hashlib.sha256((ai.model("extract") + system + body).encode("utf-8")).hexdigest()[:20]
    cached = cache_dir / f"extract_{key}.json"
    if cached.is_file():
        return json.loads(cached.read_text(encoding="utf-8"))
    result = ai.json("extract", system, f"<rfp>\n{body}\n</rfp>")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached.write_text(json.dumps(result), encoding="utf-8")
    return result


def build_package(workspace: Path, ai: Optional[Ai] = None, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = cfg or config()
    store = Store(workspace)
    locked = store.artifacts / "00_parsed_rfp.md"
    if not locked.is_file():
        raise ProposalNotReady("The RFP text is locked at Gate 1 approval; approve Gate 1 first.")
    qualification = json.loads((store.artifacts / "01_qualification.json").read_text(encoding="utf-8")) \
        if (store.artifacts / "01_qualification.json").is_file() else {}

    pages, addendum = split_pages(locked.read_text(encoding="utf-8", errors="replace"))
    for page in pages:
        page["_norm"] = normalize(page["text"])
    ai = ai or Ai(cfg=cfg)
    ex = cfg["extract"]
    chunks = chunk_pages(pages, int(ex["chunk_tokens"]))
    tracker = progress.Tracker(workspace, "read", len(chunks))

    def extract(chunk: List[Dict[str, Any]]) -> Dict[str, Any]:
        try:
            return _extract(ai, chunk, store.path("cache"))
        finally:
            tracker.tick()

    results = ai.map(extract, chunks)

    allowed_types = set(cfg["requirement_types"])
    gate1 = _gate1_requirements(qualification)
    kept: List[Dict[str, Any]] = []
    dropped = 0
    documents, outline, forms = [], [], []
    for result in results:
        for raw in result.get("requirements") or []:
            quote = str(raw.get("quote") or "").strip()
            label = find_quote(quote, pages, str(raw.get("page") or "")) if len(quote) >= int(ex["min_quote_chars"]) else None
            if not label or not str(raw.get("text") or "").strip():
                dropped += 1
                continue
            text = str(raw["text"]).strip()
            if any(overlap(text, g["text"]) >= float(ex["gate1_overlap"]) for g in gate1):
                continue
            twin = next((k for k in kept if overlap(text, k["text"]) >= float(ex["duplicate_similarity"])), None)
            if twin:
                twin["pages"] = sorted(set(twin["pages"]) | {label})
                continue
            priority = str(raw.get("priority") or "mandatory").lower()
            kept.append({"id": "", "type": raw.get("type") if raw.get("type") in allowed_types else "technical",
                         "priority": priority if priority in ("mandatory", "desirable", "disqualifier") else "mandatory",
                         "text": text, "quote": quote, "pages": [label], "source": "extracted"})
        documents += [d for d in result.get("documents") or [] if d.get("title")]
        outline += [o for o in result.get("outline") or [] if o.get("title")]
        forms += [f for f in result.get("forms") or [] if f.get("title")]
    for number, req in enumerate(kept, start=1):
        req["id"] = f"RQ-{number:03d}"

    package = {
        "schema": "rfp_package.v1",
        "built_at": now_iso(),
        "source_hash": hashlib.sha256(locked.read_bytes()).hexdigest(),
        "tender": _tender(qualification),
        "pages": [{k: v for k, v in p.items() if k != "_norm"} for p in pages],
        "requirements": gate1 + kept,
        "evaluation": _evaluation(qualification),
        "submission": {"documents": _unique(documents, "title"), "prescribed_outline": _unique(outline, "title"),
                       "forms": _unique(forms, "title")},
        "gate1_notes": addendum,
        "stats": {"pages": len(pages), "chunks": len(results), "gate1_requirements": len(gate1),
                  "extracted_requirements": len(kept), "dropped_unverified_quotes": dropped},
    }
    store.write("rfp_package.json", package)
    return package


def _unique(items: List[Dict[str, Any]], key: str) -> List[Dict[str, Any]]:
    seen, found = set(), []
    for item in items:
        mark = normalize(str(item.get(key)))
        if mark and mark not in seen:
            seen.add(mark)
            found.append(item)
    return found


def add_requirement(workspace: Path, fields: Dict[str, Any]) -> Dict[str, Any]:
    """A requirement the bid team adds by hand (source "user")."""
    store = Store(workspace)
    package = store.need("rfp_package.json", "Adding a requirement")
    if not str(fields.get("text") or "").strip():
        raise ValueError("A requirement needs text.")
    numbers = [int(r["id"][3:]) for r in package["requirements"] if re.fullmatch(r"RQ-\d+", r["id"])]
    req = {"id": f"RQ-{max(numbers, default=0) + 1:03d}", "type": fields.get("type") or "technical",
           "priority": fields.get("priority") or "mandatory", "text": str(fields["text"]).strip(), "quote": None,
           "pages": [str(fields["page"])] if fields.get("page") else [], "source": "user"}
    if req["type"] not in config()["requirement_types"]:
        raise ValueError(f"Unknown requirement type '{req['type']}'.")
    package["requirements"].append(req)
    store.write("rfp_package.json", package)
    return req


def update_requirement(workspace: Path, req_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    """Corrections: type, priority, text, or not applicable (with a reason)."""
    store = Store(workspace)
    package = store.need("rfp_package.json", "Editing a requirement")
    req = next((r for r in package["requirements"] if r["id"] == req_id), None)
    if req is None:
        raise KeyError(req_id)
    if "type" in fields and fields["type"] not in config()["requirement_types"]:
        raise ValueError(f"Unknown requirement type '{fields['type']}'.")
    if fields.get("not_applicable") and not str(fields.get("reason") or "").strip():
        raise ValueError("Marking a requirement not applicable needs a reason.")
    for key in ("type", "priority", "text", "not_applicable", "reason"):
        if key in fields:
            req[key] = fields[key]
    req["edited"] = True
    store.write("rfp_package.json", package)
    return req
