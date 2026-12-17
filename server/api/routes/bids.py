"""Bids, Ingestion, Intake Progress & Notifications Domain Router (/api/bids)."""

from __future__ import annotations

from typing import List, Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from server.api.deps import (
    ALLOWED_RFP_EXTENSIONS,
    ROOT_DIR,
    validate_extension,
    verify_internal_token,
)
from engines.qualifier.core.doc_reader import DocReader
from server.core.pipeline import BidPipeline
from server.core.registry import (
    delete_workspace,
    ingest_uploaded_files,
    list_notifications,
    list_workspace_summaries,
    mark_notification_read,
    mark_rfp_notifications_read,
    trigger_async_intake,
)
from server.core.schemas import PIPELINE_STAGE_CATALOG
from server.shared.io import read_json_safe
from server.shared.paths import validate_rfp_slug

router = APIRouter(
    prefix="/api/bids",
    tags=["bids"],
    dependencies=[Depends(verify_internal_token)],
)


class MarkRfpReadRequest(BaseModel):
    rfp_id: str


@router.get("/stages")
def get_pipeline_stages() -> dict:
    return {"stages": PIPELINE_STAGE_CATALOG}


@router.get("/notifications")
def get_notifications(limit: int = 40) -> dict:
    items = list_notifications(ROOT_DIR, limit=limit)
    unread = sum(1 for item in items if not item.get("read"))
    return {"notifications": items, "unread_count": unread}


@router.post("/notifications/{notification_id}/read")
def read_single_notification(notification_id: str) -> dict:
    ok = mark_notification_read(ROOT_DIR, notification_id)
    return {"status": "ok" if ok else "not_found"}


@router.post("/notifications/mark-rfp-read")
def read_rfp_notifications(body: MarkRfpReadRequest) -> dict:
    clean_id = validate_rfp_slug(body.rfp_id)
    count = mark_rfp_notifications_read(ROOT_DIR, clean_id)
    return {"status": "ok", "marked": count}


@router.get("")
def list_bids() -> dict:
    return {"bids": list_workspace_summaries(ROOT_DIR)}


@router.post("/ingest", status_code=201)
async def ingest_bid(
    rfp_id: str = Form(...),
    auto_run: bool = Form(True),
    file: Optional[UploadFile] = File(default=None),
    files: List[UploadFile] = File(default=[]),
) -> dict:
    uploads: List[UploadFile] = list(files or [])
    if file is not None:
        uploads.append(file)
    if not uploads:
        raise HTTPException(status_code=400, detail="At least one RFP file is required.")

    pairs: List[Tuple[str, object]] = []
    for up in uploads:
        fname = up.filename or "rfp.md"
        validate_extension(fname, ALLOWED_RFP_EXTENSIONS)
        pairs.append((fname, up.file))

    try:
        clean_id = validate_rfp_slug(rfp_id)
        state = ingest_uploaded_files(ROOT_DIR, rfp_id=clean_id, files=pairs, append=False)
        if auto_run:
            trigger_async_intake(ROOT_DIR, clean_id)
            state.intake_status = "QUEUED"
        return {"status": "created", "state": state.model_dump()}
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{rfp_id}/append-files")
async def append_bid_files(
    rfp_id: str,
    auto_run: bool = Form(False),
    file: Optional[UploadFile] = File(default=None),
    files: List[UploadFile] = File(default=[]),
) -> dict:
    uploads: List[UploadFile] = list(files or [])
    if file is not None:
        uploads.append(file)
    if not uploads:
        raise HTTPException(status_code=400, detail="At least one file is required.")

    pairs: List[Tuple[str, object]] = []
    for up in uploads:
        fname = up.filename or "addendum.md"
        validate_extension(fname, ALLOWED_RFP_EXTENSIONS)
        pairs.append((fname, up.file))

    try:
        clean_id = validate_rfp_slug(rfp_id)
        state = ingest_uploaded_files(ROOT_DIR, rfp_id=clean_id, files=pairs, append=True)
        if auto_run:
            trigger_async_intake(ROOT_DIR, clean_id)
            state.intake_status = "QUEUED"
        return {"status": "appended", "state": state.model_dump()}
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{rfp_id}/intake-status")
def get_intake_status(rfp_id: str) -> dict:
    try:
        clean_id = validate_rfp_slug(rfp_id)
        st = BidPipeline(root_dir=ROOT_DIR)._get_state_manager(clean_id).load()
        return {
            "rfp_id": clean_id,
            "intake_status": st.intake_status,
            "intake_error": st.intake_error,
            "current_stage": st.current_stage.value,
            "qualification_decision": st.qualification_decision,
            "source_files": st.source_files,
            "stage_runs": {k: v.model_dump() for k, v in st.stage_runs.items()},
        }
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{rfp_id}/status")
def get_bid_status(rfp_id: str) -> dict:
    try:
        clean_id = validate_rfp_slug(rfp_id)
        return BidPipeline(root_dir=ROOT_DIR).get_status_summary(clean_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{rfp_id}/parsed")
def get_parsed_structure(rfp_id: str) -> dict:
    clean_id = validate_rfp_slug(rfp_id)
    ws_dir = ROOT_DIR / "workspaces" / clean_id
    struct_path = DocReader.resolve_cached_structure_path(ws_dir)
    data = read_json_safe(struct_path) if struct_path else None
    if data is None:
        raise HTTPException(status_code=404, detail=f"Parsed structure not found for '{clean_id}'.")
    return data


@router.delete("/{rfp_id}")
def remove_bid_workspace(rfp_id: str) -> dict:
    try:
        return delete_workspace(ROOT_DIR, rfp_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
