"""The Company Knowledge library: the pack shown as categories of records, a draft of changes, and publishing.

Categories (config `library.categories`) are views over pack sections: certificates are `registrations`, CVs are
`key_personnel`, and so on. Each record is shown with a status computed by code (expired, expiring soon, expiring
before an open tender's deadline, proof missing, archived) and the documents that prove it.

Every change goes into a draft first: an admin's edit, an archive or restore, or an approved bid team request.
A draft change set has the same shape as a request (JSON-Patch changes + attached files, referenced as NEW-1 ...),
so all of them share one code path (`suggestions._materialize`). Publish applies every set, in order, to the latest
pack, saves one new version (the previous one is kept) and rebuilds the knowledge once. Records are never deleted:
they are archived (`archived: true`) and drop out of company knowledge.
"""

from __future__ import annotations

import copy
import json
import shutil
import threading
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from engines.knowledge.build import build_knowledge
from engines.knowledge.intake import (PREFILL_LEVELS, _inline_refs, _strip_extensions, extract_text, record_errors,
                                      remove_personal_data)
from engines.knowledge import pack as kp
from engines.knowledge.pack import (ARCHIVED, REPO_ROOT, PackError, audit, get_pointer, is_archived, load_pack,
                                    load_schema, now_iso, path, period, save_pack)
from engines.knowledge.records import Renderer, evidence_ids_of
from engines.knowledge import forms
from engines.knowledge import suggestions as requests
from server.shared.io import atomic_write_json, read_json_safe

_LOCK = threading.RLock()


def _cfg() -> Dict[str, Any]:
    return kp.config()  # looked up at call time, so config changes (and tests) apply
OPEN_STAGES_DONE = {"COMPLETED"}


# ------------------------------------------------------------------ categories

def categories() -> List[Dict[str, Any]]:
    return list(_cfg()["library"]["categories"])


def category(category_id: str) -> Dict[str, Any]:
    found = next((c for c in categories() if c["id"] == category_id), None)
    if found is None:
        raise KeyError(f"unknown category: {category_id}")
    return found


def _pointer(cat: Dict[str, Any]) -> str:
    return "/" + cat["section"].replace(".", "/")


def _schema_at(section: str, schema: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The JSON Schema of one record of a section (or of the object, for single sections), for the edit form."""
    schema = schema or load_schema(load_pack()["meta"]["schema_version"])
    defs = schema.get("$defs", {})
    node: Dict[str, Any] = schema
    for part in section.split("."):
        node = _inline_refs(node, defs)["properties"][part]
    node = _inline_refs(node, defs)
    if node.get("type") == "array":
        node = _inline_refs(node["items"], defs)
    return _strip_extensions(node)


# ------------------------------------------------------------------ draft

def load_draft() -> List[Dict[str, Any]]:
    return read_json_safe(path("draft_file"), []) or []


def _save_draft(sets: List[Dict[str, Any]]) -> None:
    atomic_write_json(path("draft_file"), sets)


def draft_pack(pack: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """The pack as it will be after Publish, and which records the draft changes (record pointer -> draft id).
    A record added by the draft is reported at the position it will take."""
    current = pack or load_pack()
    changed: Dict[str, str] = {}
    for item in load_draft():
        before = {"/evidence": len(current.get("evidence") or [])}
        for change in item["changes"]:
            if change["path"].endswith("/-"):
                base = change["path"][:-2]
                before.setdefault(base, len(get_pointer(current, base) or []))
        current, _ = requests._materialize(current, item["changes"], item["attachments"])
        added: Dict[str, int] = {"/evidence": len(item["attachments"])}
        for change in item["changes"]:
            if change["path"].endswith("/-"):
                base = change["path"][:-2]
                changed[f"{base}/{before[base] + added.get(base, 0)}"] = item["id"]
                added[base] = added.get(base, 0) + 1
            else:
                changed[_record_pointer(change["path"])] = item["id"]
        for n in range(len(item["attachments"])):  # documents the change set adds
            changed[f"/evidence/{before['/evidence'] + n}"] = item["id"]
    return current, changed


def _record_pointer(change_path: str) -> str:
    """The record a change path touches: "/projects/4/status" -> "/projects/4"; "/company/offices" -> "/company"."""
    for cat in categories():
        base = _pointer(cat)
        if cat.get("single"):
            if change_path == base or change_path.startswith(base + "/"):
                return base
        elif change_path.startswith(base + "/"):
            return base + "/" + change_path[len(base) + 1:].split("/")[0]
    return change_path


def _stage_files(set_id: str, files: List[Dict[str, Any]], start: int = 1) -> List[Dict[str, Any]]:
    """Copies uploaded files into the pending folder as attachments NEW-<start>, NEW-<start+1>, ..."""
    staged = []
    for offset, item in enumerate(files):
        n = start + offset
        name = requests.safe_file_name(item["file_name"])
        stored = f"{set_id}/{n}_{name}"
        target = path("pending_dir") / stored
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(item["source"], target)
        staged.append({"ref": f"NEW-{n}", "file_name": name, "record": dict(item["record"]), "stored": stored})
    return staged


def _add_set(entry: Dict[str, Any], *, category_id: Optional[str] = None, pointer: Optional[str] = None) -> Dict[str, Any]:
    """Validates the draft with one more change set (the whole pack must stay valid), then saves it. Errors in the
    record being saved (`pointer`) come back in words, by field (forms.FormError)."""
    with _LOCK:
        sets = load_draft()
        pack = load_pack()
        try:
            for item in sets + [entry]:
                pack, _ = requests._materialize(pack, item["changes"], item["attachments"])
        except (ValueError, PackError) as exc:
            shutil.rmtree(path("pending_dir") / entry["id"], ignore_errors=True)
            if isinstance(exc, PackError) and category_id and pointer:
                fields = forms.readable_errors(category_id, exc.errors, pointer)
                if fields:
                    raise forms.FormError(exc.errors, fields) from exc
            raise
        _save_draft(sets + [entry])
    audit("draft.added", entry["author"], draft_id=entry["id"], kind=entry["kind"], category=entry.get("category"))
    return entry


def proof_record(cat: Dict[str, Any], title: str) -> Dict[str, Any]:
    """The evidence record for a file uploaded as a record's proof (the admin can refine it in the Document library)."""
    return {"category": cat.get("proof_category") or "other", "title": f"{cat.get('proof_label') or 'Document'}: {title}"[:200],
            "issuer": None, "reference_number": None, "issue_date": None, "expiry_date": None, "fiscal_years": [],
            "is_superseded": False, "superseded_by": None,
            "sensitivity": "restricted" if cat.get("restricted") else "internal",
            "disclosure": {"attachable": not cat.get("restricted"), "mode": "internal_only" if cat.get("restricted") else "full",
                           "client_consent_required": False, "note": None}}


def save_record(category_id: str, record: Dict[str, Any], *, actor: str, index: Optional[int] = None,
                proof_files: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Adds (index None) or replaces a record as a draft change. `proof_files`: [{"source", "file_name", "field"}]:
    each file becomes a document and its id goes into `field` (one of the category's proof fields)."""
    cat = category(category_id)
    view, _ = draft_pack()
    ptr = _pointer(cat)
    items = get_pointer(view, ptr)
    previous = items if cat.get("single") else (items[int(index)] if index is not None and isinstance(items, list)
                                                 and 0 <= int(index) < len(items) else None)
    target = ptr if cat.get("single") else f"{ptr}/{int(index) if index is not None else len(items or [])}"
    record = forms.complete(category_id, {k: v for k, v in copy.deepcopy(record).items() if v is not None or k != ARCHIVED},
                            view, index=index, previous=previous if isinstance(previous, dict) else None)
    set_id = f"D-{uuid.uuid4().hex[:8]}"
    title = Renderer(load_pack(), _cfg()).render(cat["title"], record)[:120]
    files = []
    for n, item in enumerate(proof_files or [], start=1):
        field = item.get("field")
        if field not in (cat.get("proof") or []):
            raise ValueError(f"{field!r} is not a proof field of {cat['label']}")
        ref = f"NEW-{n}"  # replaced by the document's evidence id at Publish
        record[field] = list(record.get(field) or []) + [ref] if field.endswith("_ids") else ref
        files.append({**item, "record": proof_record(cat, title)})
    if cat["section"] == "evidence" and index is None and files:
        raise ValueError("add a document with its own file (Other documents: Add)")
    if cat.get("single"):
        changes = [{"op": "replace", "path": ptr, "value": record}]
    elif index is None:
        changes = [{"op": "add", "path": f"{ptr}/-", "value": record}]
    else:
        changes = [{"op": "replace", "path": f"{ptr}/{int(index)}", "value": record}]
    entry = {"id": set_id, "kind": "add" if index is None and not cat.get("single") else "edit", "category": category_id,
             "title": title, "summary": f"{'Added' if index is None and not cat.get('single') else 'Edited'} {title}",
             "changes": changes, "attachments": _stage_files(set_id, files), "author": actor, "at": now_iso()}
    return _add_set(entry, category_id=category_id, pointer=target)


def add_document(record: Dict[str, Any], file: Dict[str, Any], *, actor: str) -> Dict[str, Any]:
    """Adds a document (Document library) with its file; its evidence id and stored name are assigned at Publish."""
    set_id = f"D-{uuid.uuid4().hex[:8]}"
    view, _ = draft_pack()
    fields = {k: v for k, v in forms.complete("documents", record, view, index=None).items()
              if k not in ("evidence_id", "file_name")}  # both assigned at Publish
    entry = {"id": set_id, "kind": "add", "category": "documents", "title": str(fields.get("title") or file["file_name"])[:120],
             "summary": f"Added document {fields.get('title') or file['file_name']}", "changes": [],
             "attachments": _stage_files(set_id, [{**file, "record": fields}]), "author": actor, "at": now_iso()}
    return _add_set(entry, category_id="documents", pointer=f"/evidence/{len(view.get('evidence') or [])}")


def set_archived(category_id: str, index: int, archived: bool, *, actor: str) -> Dict[str, Any]:
    """Archives (or restores) a record: kept in the pack, left out of company knowledge."""
    cat = category(category_id)
    if cat.get("single"):
        raise ValueError(f"{cat['label']} cannot be archived")
    view, _ = draft_pack()
    item = get_pointer(view, f"{_pointer(cat)}/{int(index)}")
    if not isinstance(item, dict):
        raise KeyError(f"{category_id} #{index}")
    record = {k: v for k, v in item.items() if k != ARCHIVED}
    if archived:
        record[ARCHIVED] = True
    title = Renderer(view, _cfg()).render(cat["title"], item)[:120]
    entry = {"id": f"D-{uuid.uuid4().hex[:8]}", "kind": "archive" if archived else "restore", "category": category_id,
             "title": title, "summary": f"{'Archived' if archived else 'Restored'} {title}",
             "changes": [{"op": "replace", "path": f"{_pointer(cat)}/{int(index)}", "value": record}],
             "attachments": [], "author": actor, "at": now_iso()}
    return _add_set(entry)


def discard(draft_id: str, *, actor: str) -> None:
    """Drops one unpublished change. An approved request goes back to the Requests inbox."""
    with _LOCK:
        sets = load_draft()
        target = next((s for s in sets if s["id"] == draft_id), None)
        if target is None:
            raise KeyError(draft_id)
        _save_draft([s for s in sets if s["id"] != draft_id])
        if target.get("suggestion_id"):
            _update_request(target["suggestion_id"], status="pending", decided_by=None, decided_at=None, draft_id=None)
        else:
            shutil.rmtree(path("pending_dir") / draft_id, ignore_errors=True)
    audit("draft.discarded", actor, draft_id=draft_id)


def publish(*, actor: str) -> Dict[str, Any]:
    """Applies every draft change to the latest pack, saves one new version and rebuilds the knowledge once."""
    with _LOCK:
        sets = load_draft()
        if not sets:
            raise ValueError("there are no unpublished changes")
        pack, placed = load_pack(), []
        for item in sets:
            pack, done = requests._materialize(pack, item["changes"], item["attachments"])
            placed += done
        evidence_dir = path("evidence_dir")
        evidence_dir.mkdir(parents=True, exist_ok=True)
        for item in placed:
            shutil.copyfile(path("pending_dir") / item["stored"], evidence_dir / item["file_name"])
        version = save_pack(pack, actor=actor, reason=f"published {len(sets)} change(s)")
        for item in sets:
            if item.get("suggestion_id"):
                _update_request(item["suggestion_id"], published=True, pack_version=version)
            folder = item["suggestion_id"] if item.get("suggestion_id") else item["id"]
            shutil.rmtree(path("pending_dir") / folder, ignore_errors=True)
        _save_draft([])
    audit("draft.published", actor, pack_version=version, changes=len(sets))
    return {"pack_version": version, "published": len(sets), "build": build_knowledge(actor=actor)}


# ------------------------------------------------------------------ requests (from the bid team)

def _update_request(suggestion_id: str, **fields: Any) -> Dict[str, Any]:
    with requests._LOCK:
        items = requests._load()
        target = next((s for s in items if s["id"] == suggestion_id), None)
        if target is None:
            raise KeyError(suggestion_id)
        target.update(fields)
        requests._save(items)
        return target


def changes_for(category_id: str, record: Dict[str, Any], index: Optional[int]) -> List[Dict[str, Any]]:
    """The change that puts a reviewed record in place (the admin's form when approving a request), completed like a
    saved record (ids, defaults, privacy fields)."""
    cat = category(category_id)
    ptr = _pointer(cat)
    view, _ = draft_pack()
    items = get_pointer(view, ptr)
    previous = items if cat.get("single") else (items[int(index)] if index is not None and isinstance(items, list)
                                                 and 0 <= int(index) < len(items) else None)
    record = forms.complete(category_id, record, view, index=index, previous=previous if isinstance(previous, dict) else None)
    if cat.get("single"):
        return [{"op": "replace", "path": ptr, "value": record}]
    return [{"op": "add", "path": f"{ptr}/-", "value": record}] if index is None else \
        [{"op": "replace", "path": f"{ptr}/{int(index)}", "value": record}]


def accept_request(suggestion_id: str, *, actor: str, changes: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Approves a request into the draft (published with the next Publish). The admin's `changes` replace the
    request's own; a request with neither changes nor files needs them."""
    target = next((s for s in requests.list_suggestions("pending") if s["id"] == suggestion_id), None)
    if target is None:
        raise KeyError(suggestion_id)
    applied = [requests._clean(c) for c in changes] if changes else target["changes"]
    if not applied and not target["attachments"]:
        raise ValueError("this request has no change yet: fill in the record before approving")
    entry = {"id": f"D-{uuid.uuid4().hex[:8]}", "kind": "request", "category": None, "suggestion_id": suggestion_id,
             "title": (target.get("requirement") or target.get("note") or suggestion_id)[:120],
             "summary": f"Request from {target['author']}" + (f" ({target['rfp_id']})" if target.get("rfp_id") else ""),
             "changes": applied, "attachments": target["attachments"], "author": actor, "at": now_iso()}
    _add_set(entry)
    _update_request(suggestion_id, status="approved", decided_by=actor, decided_at=now_iso(), changes=applied,
                    draft_id=entry["id"], published=False)
    audit("suggestion.approved", actor, suggestion_id=suggestion_id, draft_id=entry["id"])
    return entry


def propose_for_request(suggestion_id: str, *, llm: Optional[Callable[[str, str], str]] = None) -> Dict[str, Any]:
    """The AI's reading of a request as one record change, for the admin to check (nothing is saved).
    Returns {category, index, current, proposed, errors, explanation, sent_to_llm, message}."""
    target = next((s for s in requests.list_suggestions() if s["id"] == suggestion_id), None)
    if target is None:
        raise KeyError(suggestion_id)
    settings = _cfg()
    empty = {"category": None, "index": None, "current": None, "proposed": None, "errors": [], "explanation": "",
             "sent_to_llm": False}
    if not settings["library"].get("request_mapping", True):
        return {**empty, "message": "AI mapping is off: choose the record and fill it in."}
    view, _ = draft_pack()
    renderer = Renderer(view, settings)
    schema = load_schema(view["meta"]["schema_version"])
    catalog = []
    for cat in categories():
        if cat.get("restricted"):
            continue  # financials and rates are never sent to the AI
        data = get_pointer(view, _pointer(cat))
        rows = [] if cat.get("single") else [f"{i}: {renderer.render(cat['title'], it)}" for i, it in enumerate(data or [])
                                              if isinstance(it, dict) and not is_archived(it)][:80]
        fields = {k: (v.get("enum") or v.get("type")) for k, v in _schema_at(cat["section"], schema).get("properties", {}).items()
                  if k != ARCHIVED}
        catalog.append({"category": cat["id"], "label": cat["label"], "single": bool(cat.get("single")),
                        "fields": fields, "records": rows})
    document = ""
    allowed = PREFILL_LEVELS.get(settings["intake"]["ai_prefill"], [])
    for attachment in target.get("attachments") or []:
        if attachment["record"].get("sensitivity", "internal") in allowed:
            text = extract_text(path("pending_dir") / attachment["stored"])
            if text.strip():
                document = remove_personal_data(text)[: int(settings["intake"]["max_text_chars"]) // 2]
                break
    system = (
        "You map one request from a bid team to a change in a company knowledge base. The request is an answer the team "
        "gave to a tender requirement, optionally with an attached document. Choose the ONE category and record it "
        "updates (index from the records list), or 'add' a new record, or 'none' when it is not company knowledge. "
        "Return ONLY JSON: {\"category\": id, \"action\": \"update\"|\"add\"|\"none\", \"index\": number|null, "
        "\"fields\": {only the fields to set, using the listed field names and allowed values}, \"explanation\": "
        "one sentence}. "
        "STRICT RULES: "
        "1. NEVER update company.legal_name, company.entity_type, or company.incorporation unless the answer EXPLICITLY "
        "asks to rename the company or correct its registered legal name/incorporation details. Mentioning the company's "
        "name or short name as the subject of a sentence (e.g. 'App In Snap delivers end-to-end software solutions') is NOT a name change. "
        "2. Only choose a specific category (company, capabilities, policies, certificates, oem, projects, people) when the "
        "fact genuinely fits that category's fields. "
        "3. If the answer states a real company fact, status, or declaration that does NOT fit any specific category "
        "(for example, being an original manufacturer, a general eligibility status, or another company declaration), "
        "choose category 'other' with action 'add' (or 'update' if an existing 'other' record covers the same topic), "
        "setting a clear descriptive 'label', optional 'topic', and the exact factual 'statement'. "
        "4. Copy values exactly as the request or document states them; never invent a value. Dates are "
        "YYYY-MM-DD (or YYYY-MM / YYYY when no day is given).")
    company_info = view.get("company") or {}
    user = json.dumps({
        "requirement": target.get("requirement"),
        "answer": target.get("note"),
        "tender": target.get("rfp_id"),
        "existing_company": {
            "legal_name": company_info.get("legal_name"),
            "aliases": company_info.get("aliases") or [],
        },
        "document": document or None,
        "categories": catalog,
    }, ensure_ascii=False)
    try:
        raw = (llm or _llm)(system, user)
        answer = json.loads(raw)
    except (RuntimeError, TypeError, json.JSONDecodeError) as exc:
        return {**empty, "message": f"The AI could not read this request ({str(exc)[:120]}): choose the record and fill it in."}
    if not isinstance(answer, dict) or answer.get("action") not in ("update", "add") or answer.get("category") not in \
            {c["category"] for c in catalog}:
        return {**empty, "sent_to_llm": True, "explanation": str((answer or {}).get("explanation") or ""),
                "message": "The AI found no company record to change: choose one, or reject the request."}
    cat = category(answer["category"])
    fields = answer.get("fields") if isinstance(answer.get("fields"), dict) else {}

    # Guardrail: never allow an implicit legal_name overwrite when the user didn't ask to rename the company
    note_text = str(target.get("note") or "").strip()
    note_lower = note_text.lower()
    explicit_rename = any(phrase in note_lower for phrase in ("legal name", "company name", "rename", "changed name", "name change", "registered name"))
    if cat["id"] == "company" and "legal_name" in fields and not explicit_rename:
        fields = {k: v for k, v in fields.items() if k != "legal_name"}
        if not fields and any(c["category"] == "other" for c in catalog) and note_text:
            cat = category("other")
            answer = {
                "category": "other",
                "action": "add",
                "index": None,
                "explanation": "Recorded as a new entry under Other information instead of altering the company legal name.",
            }
            req_title = str(target.get("requirement") or "").strip()
            label = (req_title[:80] if req_title else note_text[:80]).strip(" .:-") or "Company fact"
            fields = {"label": label, "topic": "Eligibility", "statement": note_text}

    index = answer.get("index") if answer["action"] == "update" and not cat.get("single") else None
    current = get_pointer(view, _pointer(cat) if cat.get("single") else f"{_pointer(cat)}/{int(index)}") \
        if (cat.get("single") or isinstance(index, int)) else None
    if answer["action"] == "update" and not isinstance(current, dict):
        current, index = None, None  # an index that does not exist: treat as a new record
    proposed = {**(current or {}), **fields}
    if cat.get("single"):
        errors = []
    else:
        completed = forms.complete(cat["id"], proposed, view, index=index, previous=current)
        raw_errors = record_errors(cat["section"], completed)
        readable = forms.readable_errors(cat["id"], [f"/rec{e}" for e in raw_errors], "/rec")
        errors = list(readable.values()) if readable else raw_errors
    return {"category": cat["id"], "index": index, "current": current, "proposed": proposed, "errors": errors,
            "explanation": str(answer.get("explanation") or ""), "sent_to_llm": True,
            "message": "Proposed by AI from the request: check every value before approving."}


def _llm(system: str, user: str) -> str:
    from server.llm.groq_client import GroqClient, resolve_groq_model

    settings = _cfg()["intake"]
    client = GroqClient(REPO_ROOT, model=settings.get("model") or resolve_groq_model(REPO_ROOT, "default_model"))
    if not client.is_configured():
        raise RuntimeError("GROQ_API_KEY is not configured")
    return client.complete([{"role": "system", "content": system}, {"role": "user", "content": user}],
                           temperature=float(settings["temperature"]), max_tokens=int(settings["max_output_tokens"]),
                           json_mode=True).content


# ------------------------------------------------------------------ views

def open_tenders(today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Bids not yet completed whose submission deadline is still ahead (for "expires before the deadline")."""
    from engines.discovery.core.filters import parse_tender_date

    today = today or date.today()
    found = []
    for ws in sorted((REPO_ROOT / "workspaces").glob("*/artifacts/01_qualification.json")):
        state = read_json_safe(ws.parent.parent / "state.json", {}) or {}
        if str(state.get("current_stage") or "").upper() in OPEN_STAGES_DONE:
            continue
        report = read_json_safe(ws, {}) or {}
        deadline = parse_tender_date(str(report.get("submission_deadline") or ""))
        if deadline and deadline >= today:
            found.append({"rfp_id": ws.parent.parent.name, "title": report.get("project_title") or ws.parent.parent.name,
                          "deadline": deadline})
    return found


def _evidence_index(pack: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {e["evidence_id"]: e for e in pack.get("evidence") or []}


TONE_ORDER = {"danger": 0, "warning": 1, "info": 2}
ATTENTION = ("danger", "warning")  # what can cost a bid; "info" (proof missing, no expiry date) is only a filter


def _status(item: Dict[str, Any], cat: Dict[str, Any], today: date, warn_days: int,
            tenders: List[Dict[str, Any]]) -> Tuple[str, str, List[Dict[str, str]]]:
    """(tone, label, flags), computed from the record itself: danger (expired, suspended) and warning (expires soon or
    before an open tender's deadline) need attention; info (proof missing, no expiry date) is shown quietly."""
    if is_archived(item):
        return "muted", "Archived", []
    flags: List[Dict[str, str]] = []
    if str(item.get("status") or "").lower() in ("expired", "suspended"):
        flags.append({"tone": "danger", "text": str(item["status"]).capitalize()})
    field = cat.get("expiry")
    if field and not item.get(cat.get("never_expires") or ""):
        value = item.get(field)
        if value:
            earliest, latest = period(str(value))
            if latest < today:
                flags.append({"tone": "danger", "text": f"Expired {value}"})
            elif earliest <= today + timedelta(days=warn_days):
                flags.append({"tone": "warning", "text": f"Expires {value}"})
            before = [t for t in tenders if earliest < t["deadline"]]
            if before and latest >= today:
                first = min(before, key=lambda t: t["deadline"])
                flags.append({"tone": "warning", "text": f"Expires before the {first['title'][:60]} deadline "
                                                         f"({first['deadline'].isoformat()})"
                                                         + (f" and {len(before) - 1} more" if len(before) > 1 else "")})
        elif cat.get("expiry_required"):
            flags.append({"tone": "info", "text": "No expiry date recorded"})
    proof = cat.get("proof") or []
    if proof and not any(item.get(f) for f in proof):
        flags.append({"tone": "info", "text": f"No {_lower_first(cat.get('proof_label') or 'proof')}"})
    flags.sort(key=lambda f: TONE_ORDER[f["tone"]])
    return (flags[0]["tone"], flags[0]["text"], flags) if flags else ("ok", "Up to date", [])


def _lower_first(label: str) -> str:
    """"Completion certificate" -> "completion certificate"; an acronym ("CV") stays as it is."""
    word = label.split(" ")[0]
    return label if word.isupper() else label[:1].lower() + label[1:]


def _display(item: Dict[str, Any], schema: Dict[str, Any]) -> Dict[str, Any]:
    """The record with its fixed-choice codes in words ("sector_regulator" -> "Sector regulator"), for titles and columns."""
    props = schema.get("properties") or {}
    return {k: (str(v).replace("_", " ").capitalize() if isinstance(v, str) and (props.get(k) or {}).get("enum") else v)
            for k, v in item.items()}


def _linked_evidence(pack: Dict[str, Any]) -> set:
    """Documents that prove a record (shown inside that record); the rest are "Other documents"."""
    linked: set = set()
    for cat in categories():
        if cat["section"] == "evidence":
            continue
        data = get_pointer(pack, _pointer(cat))
        for item in ([data] if cat.get("single") else data or []):
            if isinstance(item, dict):
                linked.update(evidence_ids_of(item))
    return linked


def _section_issues(health: Dict[str, Any], cat: Dict[str, Any]) -> List[str]:
    """Critical data-health findings inside a category's section (e.g. a fiscal year with missing figures)."""
    base = _pointer(cat)
    return [i["message"].replace("_", " ") for i in health.get("issues") or []
            if i["severity"] == "critical" and (i["pointer"] == base or i["pointer"].startswith(base + "/"))]


def _row(cat: Dict[str, Any], index: Optional[int], item: Dict[str, Any], renderer: Renderer, evidence: Dict[str, Dict[str, Any]],
         changed: Dict[str, str], today: date, warn_days: int, tenders: List[Dict[str, Any]],
         schema: Dict[str, Any]) -> Dict[str, Any]:
    pointer = _pointer(cat) if index is None else f"{_pointer(cat)}/{index}"
    tone, label, flags = _status(item, cat, today, warn_days, tenders)
    shown = _display(item, schema)
    ids = [item["evidence_id"]] if cat["section"] == "evidence" else evidence_ids_of(item)
    files = [{"evidence_id": i, "title": (evidence.get(i) or {}).get("title") or i,
              "file_name": (evidence.get(i) or {}).get("file_name"),
              "available": bool((evidence.get(i) or {}).get("file_name"))
              and (path("evidence_dir") / str(evidence[i]["file_name"])).is_file()} for i in ids if i in evidence]
    return {"index": index, "pointer": pointer, "title": renderer.render(cat["title"], shown),
            "subtitle": renderer.render(cat.get("subtitle") or "", shown).strip(" ·"),
            "columns": [{"label": k, "value": renderer.render(v, shown)} for k, v in (cat.get("columns") or {}).items()],
            "tone": tone, "status": label, "flags": flags, "evidence": files, "archived": is_archived(item),
            "unpublished": pointer in changed, "data": item}


def category_view(category_id: str, *, today: Optional[date] = None) -> Dict[str, Any]:
    """One category: its records with status and proof documents (the draft applied), the form the admin fills in
    (forms.form_spec) and a new record's starting values."""
    cat = category(category_id)
    today = today or date.today()
    view, changed = draft_pack()
    renderer, evidence = Renderer(view, _cfg()), _evidence_index(view)
    warn = int(_cfg()["library"]["expiry_warning_days"])
    tenders = open_tenders(today)
    schema = _schema_at(cat["section"], load_schema(view["meta"]["schema_version"]))
    data = get_pointer(view, _pointer(cat))
    linked = _linked_evidence(view) if cat.get("unlinked_only") else set()
    rows = [_row(cat, None, data, renderer, evidence, changed, today, warn, tenders, schema)] if cat.get("single") else \
        [_row(cat, i, it, renderer, evidence, changed, today, warn, tenders, schema) for i, it in enumerate(data or [])
         if isinstance(it, dict) and it.get("evidence_id") not in linked]
    return {"category": {k: cat.get(k) for k in ("id", "label", "description", "single", "restricted", "proof", "proof_label",
                                                 "expiry")},
            "records": rows, "issues": _section_issues(kp.health_report(view), cat),
            "form": forms.form_spec(category_id, schema, view), "blank": forms.blank(category_id)}


def overview(*, today: Optional[date] = None) -> Dict[str, Any]:
    """The page summary: per category its records, how many need attention (expired, expiring, before a tender
    deadline, critical data issues) and how many lack proof; open tender deadlines; the draft and the requests."""
    today = today or date.today()
    view, _ = draft_pack()
    warn = int(_cfg()["library"]["expiry_warning_days"])
    tenders = open_tenders(today)
    health = kp.health_report(view)
    linked = _linked_evidence(view)
    cards = []
    for cat in categories():
        data = get_pointer(view, _pointer(cat))
        items = [data] if cat.get("single") else [it for it in data or [] if isinstance(it, dict) and not is_archived(it)
                                                  and not (cat.get("unlinked_only") and it.get("evidence_id") in linked)]
        flags = [_status(it, cat, today, warn, tenders)[2] for it in items]
        cards.append({"id": cat["id"], "label": cat["label"], "group": cat.get("group") or "", "count": len(items),
                      "restricted": bool(cat.get("restricted")),
                      "attention": sum(1 for f in flags if any(x["tone"] in ATTENTION for x in f)),
                      "missing": sum(1 for f in flags if any(x["tone"] == "info" for x in f)),
                      "issues": len(_section_issues(health, cat))})
    draft = load_draft()
    return {"categories": cards,
            "tenders": [{**t, "deadline": t["deadline"].isoformat()} for t in tenders],
            "draft": [{k: d.get(k) for k in ("id", "kind", "category", "title", "summary", "author", "at", "suggestion_id")}
                      | {"files": len(d.get("attachments") or [])} for d in draft],
            "requests_pending": len(requests.list_suggestions("pending")),
            "expiry_warning_days": warn}


def file_path(*, evidence_id: Optional[str] = None, suggestion_id: Optional[str] = None, ref: Optional[str] = None) -> Path:
    """A document's file for preview: a published document, or a file attached to a request."""
    if evidence_id:
        record = _evidence_index(load_pack()).get(evidence_id)
        target = path("evidence_dir") / str((record or {}).get("file_name") or "")
    else:
        request = next((s for s in requests.list_suggestions() if s["id"] == suggestion_id), None)
        attachment = next((a for a in (request or {}).get("attachments") or [] if a["ref"] == ref), None)
        target = path("pending_dir") / str((attachment or {}).get("stored") or "")
    base = path("evidence_dir") if evidence_id else path("pending_dir")
    if not target.is_file() or base.resolve() not in target.resolve().parents:
        raise KeyError(evidence_id or f"{suggestion_id}/{ref}")
    return target
