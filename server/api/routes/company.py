"""Company knowledge API (/api/company): status, health, profile, search, fact checks, the library (categories,
unpublished changes, publish), bid team requests and pack updates.

Every route needs a signed-in user whose role allows the action (server/core/permissions.yaml).
Everything returned is projected for the requested privacy profile by the engine.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from engines.knowledge import KnowledgeNotBuilt, PackError, build_knowledge, build_status, current_knowledge, save_pack
from engines.knowledge import library
from engines.knowledge.build import BuildBusy
from engines.knowledge.intake import check_attachment, prefill, record_types
from engines.knowledge.pack import config as knowledge_config
from engines.knowledge.suggestions import approve_suggestion, create_suggestion, list_suggestions, reject_suggestion
from server.api.deps import ROOT_DIR, require_permission, verify_internal_token
from server.core.permissions import is_allowed

router = APIRouter(prefix="/api/company", tags=["company-knowledge"], dependencies=[Depends(verify_internal_token)])

can_read = require_permission("knowledge.read")


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    profile: str = "internal"
    top_k: Optional[int] = Field(default=None, ge=1, le=20)


class AskRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: Optional[int] = Field(default=None, ge=1, le=20)  # None -> chat.top_k in the knowledge config
    history: List[Dict[str, Any]] = Field(default_factory=list)


class EvaluateRequest(BaseModel):
    criteria: List[Dict[str, Any]]
    profile: str = "internal"


class SuggestionPayload(BaseModel):
    """The `payload` form field of POST /suggestions (JSON)."""
    changes: List[Dict[str, Any]] = Field(default_factory=list)  # [{"op": "add", "path": "/registrations/-", "value": {...}}]
    attachments: List[Dict[str, Any]] = Field(default_factory=list)  # evidence fields per uploaded file, same order; used as NEW-1, NEW-2, ...
    rfp_id: Optional[str] = None
    requirement: Optional[str] = None
    note: Optional[str] = None  # alone (no change) for free-text Gate 1 answers; the admin picks the field
    apply: bool = False  # admins: approve straight away


class ApproveRequest(BaseModel):
    """Approving a request: the admin's reviewed record (category + index + record), or raw changes, or nothing
    (the request's own changes). It goes into the draft and is published with the next Publish."""
    changes: List[Dict[str, Any]] = Field(default_factory=list)
    category: Optional[str] = None
    index: Optional[int] = None
    record: Optional[Dict[str, Any]] = None


class RecordPayload(BaseModel):
    """The `payload` form field of POST /library/{category}/records (JSON); `proof_fields[i]` is the proof field
    `files[i]` is uploaded for. In the Document library, a new record's single file is the document itself."""
    index: Optional[int] = None
    record: Dict[str, Any]
    proof_fields: List[str] = Field(default_factory=list)


class ArchiveRequest(BaseModel):
    archived: bool = True


class RejectRequest(BaseModel):
    reason: str = ""


def _knowledge():
    try:
        return current_knowledge()
    except KnowledgeNotBuilt as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _call(fn, *args, **kwargs):
    """Runs an engine call, mapping engine errors to HTTP errors."""
    try:
        return fn(*args, **kwargs)
    except PackError as exc:  # forms.FormError adds the record's problems in words, by field
        fields = getattr(exc, "fields", None)
        raise HTTPException(status_code=422, detail={
            "message": "Some fields need attention" if fields else "company data pack would be invalid",
            "errors": exc.errors[:50], "fields": fields or {}}) from exc
    except BuildBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"not found: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _recheck_bids(build: Dict[str, Any]) -> Dict[str, Any]:
    """After a knowledge change: re-checks bids still at Gate 1 (config intake.recheck_open_bids)."""
    if build.get("status") != "built" or not knowledge_config()["intake"]["recheck_open_bids"]:
        return {**build, "bids_rechecked": []}
    from engines.qualifier import recheck_open_bids

    return {**build, "bids_rechecked": recheck_open_bids(ROOT_DIR)}


async def _save_upload(upload: UploadFile, folder: Path) -> Path:
    """Writes an upload into folder after checking its type and size (config `intake`)."""
    limit = int(knowledge_config()["intake"]["max_attachment_mb"]) * 1024 * 1024
    raw = await upload.read(limit + 1)
    _call(check_attachment, upload.filename or "", len(raw))
    target = folder / Path(upload.filename or "file").name
    target.write_bytes(raw)
    return target


# ------------------------------------------------------------------ read

@router.get("/status")
def get_status(user: dict = Depends(can_read)) -> dict:
    return build_status()


@router.get("/health")
def get_health(user: dict = Depends(can_read)) -> dict:
    return _knowledge().health


@router.get("/profile")
def get_profile(profile: str = "internal", user: dict = Depends(can_read)) -> dict:
    return _call(_knowledge().profile, profile)


@router.get("/catalog")
def get_fact_catalog(profile: str = "internal", user: dict = Depends(can_read)) -> list:
    return _call(_knowledge().catalog, profile)


@router.post("/search")
def search(body: SearchRequest, user: dict = Depends(can_read)) -> dict:
    return _call(_knowledge().search, body.query, body.profile, top_k=body.top_k)


@router.post("/ask")
def ask(body: AskRequest, user: dict = Depends(can_read)) -> dict:
    """Company knowledge Q&A (internal view), answered only from evidence cards."""
    from server.orchestrator.chat_service import answer_kb_question

    return answer_kb_question(ROOT_DIR, body.query, top_k=body.top_k, history=body.history)


@router.post("/evaluate")
def evaluate(body: EvaluateRequest, user: dict = Depends(can_read)) -> list:
    return _call(_knowledge().evaluate, body.criteria, body.profile)


# ------------------------------------------------------------------ change

@router.get("/record-types")
def get_record_types(user: dict = Depends(can_read)) -> list:
    """The kinds of records that can be added, each with its JSON Schema (forms are built from these)."""
    return _call(record_types)


@router.post("/prefill")
async def prefill_record(section: str = Form(...), sensitivity: str = Form(...), file: UploadFile = File(...),
                         user: dict = Depends(require_permission("knowledge.suggestion.create"))) -> dict:
    """AI proposal of one record from a file (config intake.ai_prefill). Nothing is saved."""
    with tempfile.TemporaryDirectory() as tmp:
        saved = await _save_upload(file, Path(tmp))
        try:
            return _call(prefill, section, saved, sensitivity=sensitivity)
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=f"AI pre-fill unavailable: {exc}") from exc


@router.post("/build")
def rebuild(force: bool = False, user: dict = Depends(require_permission("knowledge.build"))) -> dict:
    return _recheck_bids(_call(build_knowledge, force=force, actor=user["email"]))


@router.put("/pack")
async def upload_pack(file: UploadFile = File(...), user: dict = Depends(require_permission("knowledge.pack.upload"))) -> dict:
    max_mb = int(knowledge_config()["api"]["max_pack_upload_mb"])
    raw = await file.read(max_mb * 1024 * 1024 + 1)
    if len(raw) > max_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"pack file is larger than {max_mb} MB")
    try:
        pack = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=f"not valid JSON: {exc}") from exc
    version = _call(save_pack, pack, actor=user["email"], reason=f"uploaded {file.filename}")
    return {"pack_version": version, "build": _recheck_bids(_call(build_knowledge, actor=user["email"]))}


@router.get("/suggestions")
def get_suggestions(status: Optional[str] = None, user: dict = Depends(can_read)) -> list:
    return list_suggestions(status)


@router.post("/suggestions", status_code=201)
async def suggest_change(payload: str = Form(...), files: List[UploadFile] = File(default=[]),
                         user: dict = Depends(require_permission("knowledge.suggestion.create"))) -> dict:
    """Adds knowledge: changes plus attached proof files (multipart: `payload` JSON + `files`).
    Admins may pass apply=true to approve at once; otherwise an admin reviews it."""
    try:
        body = SuggestionPayload.model_validate_json(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"payload: {exc}") from exc
    if len(files) != len(body.attachments):
        raise HTTPException(status_code=400, detail=f"{len(files)} file(s) but {len(body.attachments)} attachment record(s)")
    if body.apply and not is_allowed(user.get("system_role"), "knowledge.suggestion.approve"):
        raise HTTPException(status_code=403, detail="only an admin may apply changes directly")
    with tempfile.TemporaryDirectory() as tmp:
        attachments = []
        for index, (upload, record) in enumerate(zip(files, body.attachments)):
            folder = Path(tmp) / str(index)
            folder.mkdir()
            attachments.append({"source": await _save_upload(upload, folder), "file_name": upload.filename or "file", "record": record})
        suggestion = _call(create_suggestion, body.changes, author=user["email"], attachments=attachments,
                           rfp_id=body.rfp_id, requirement=body.requirement, note=body.note)
    if not body.apply:
        return {"suggestion": suggestion}
    result = _call(approve_suggestion, suggestion["id"], actor=user["email"])
    return {**result, "build": _recheck_bids(result["build"])}


@router.post("/suggestions/{suggestion_id}/approve")
def approve(suggestion_id: str, body: Optional[ApproveRequest] = None,
            user: dict = Depends(require_permission("knowledge.suggestion.approve"))) -> dict:
    """Approves a request into the draft (Publish applies it)."""
    body = body or ApproveRequest()
    changes = body.changes
    if body.category and body.record is not None:
        changes = _call(library.changes_for, body.category, body.record, body.index)
    return {"draft": _call(library.accept_request, suggestion_id, actor=user["email"], changes=changes or None)}


@router.post("/suggestions/{suggestion_id}/propose")
def propose(suggestion_id: str, user: dict = Depends(require_permission("knowledge.suggestion.approve"))) -> dict:
    """The AI's reading of a request as one record change, for the admin to check. Nothing is saved."""
    return _call(library.propose_for_request, suggestion_id)


# ------------------------------------------------------------------ library (the Company Knowledge page)

@router.get("/library")
def get_library(user: dict = Depends(can_read)) -> dict:
    """Overview: per category what needs attention, open tender deadlines, unpublished changes, pending requests."""
    return _call(library.overview)


@router.get("/library/{category_id}")
def get_category(category_id: str, user: dict = Depends(can_read)) -> dict:
    """One category's records (unpublished changes applied), each with its status and proof documents."""
    return _call(library.category_view, category_id)


@router.post("/library/{category_id}/records", status_code=201)
async def save_record(category_id: str, payload: str = Form(...), files: List[UploadFile] = File(default=[]),
                      user: dict = Depends(require_permission("knowledge.edit"))) -> dict:
    """Adds or edits a record as an unpublished change, with proof files (multipart: `payload` JSON + `files`)."""
    try:
        body = RecordPayload.model_validate_json(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"payload: {exc}") from exc
    with tempfile.TemporaryDirectory() as tmp:
        saved = []
        for n, upload in enumerate(files):
            folder = Path(tmp) / str(n)
            folder.mkdir()
            saved.append({"source": await _save_upload(upload, folder), "file_name": upload.filename or "file"})
        if category_id == "documents" and body.index is None:
            if len(saved) != 1:
                raise HTTPException(status_code=400, detail="a new document needs exactly one file")
            return {"draft": _call(library.add_document, body.record, saved[0], actor=user["email"])}
        if len(saved) != len(body.proof_fields):
            raise HTTPException(status_code=400, detail=f"{len(saved)} file(s) but {len(body.proof_fields)} proof field(s)")
        proof = [{**item, "field": field} for item, field in zip(saved, body.proof_fields)]
        return {"draft": _call(library.save_record, category_id, body.record, actor=user["email"], index=body.index,
                               proof_files=proof)}


@router.post("/library/{category_id}/prefill")
async def prefill_library_record(category_id: str, file: UploadFile = File(...),
                                 user: dict = Depends(require_permission("knowledge.edit"))) -> dict:
    """Add from a document: the AI reads the file and proposes the form's values (nothing is saved). The category
    decides what may be read: restricted ones (financials, rates) never go to the AI."""
    from engines.knowledge import forms

    with tempfile.TemporaryDirectory() as tmp:
        saved = await _save_upload(file, Path(tmp))
        try:
            return _call(forms.prefill, category_id, saved)
        except RuntimeError as exc:
            return {"record": None, "sent_to_llm": False, "message": f"The AI could not read it ({exc}); fill in the form."}


@router.post("/library/{category_id}/records/{index}/archive")
def archive_record(category_id: str, index: int, body: ArchiveRequest,
                   user: dict = Depends(require_permission("knowledge.edit"))) -> dict:
    """Archives (or restores) a record as an unpublished change: kept for history, left out of company knowledge."""
    return {"draft": _call(library.set_archived, category_id, index, body.archived, actor=user["email"])}


@router.delete("/draft/{draft_id}")
def discard_change(draft_id: str, user: dict = Depends(require_permission("knowledge.edit"))) -> dict:
    """Drops one unpublished change (an approved request returns to the inbox)."""
    _call(library.discard, draft_id, actor=user["email"])
    return {"status": "discarded"}


@router.post("/draft/publish")
def publish(user: dict = Depends(require_permission("knowledge.edit"))) -> dict:
    """Publishes every unpublished change: one new pack version, one rebuild, open bids re-checked."""
    result = _call(library.publish, actor=user["email"])
    return {**result, "build": _recheck_bids(result["build"])}


@router.get("/files")
def get_file(evidence: Optional[str] = None, suggestion: Optional[str] = None, ref: Optional[str] = None,
             user: dict = Depends(can_read)):
    """A document for preview: a published document (`evidence`) or a file attached to a request (`suggestion` + `ref`)."""
    from fastapi.responses import FileResponse

    if not evidence and not (suggestion and ref):
        raise HTTPException(status_code=400, detail="give evidence, or suggestion and ref")
    target = _call(library.file_path, evidence_id=evidence, suggestion_id=suggestion, ref=ref)
    return FileResponse(target, filename=target.name, content_disposition_type="inline")


@router.post("/suggestions/{suggestion_id}/reject")
def reject(suggestion_id: str, body: Optional[RejectRequest] = None,
           user: dict = Depends(require_permission("knowledge.suggestion.approve"))) -> dict:
    return _call(reject_suggestion, suggestion_id, actor=user["email"], reason=(body.reason if body else ""))
