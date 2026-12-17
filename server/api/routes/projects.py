"""Compatibility Workspace & Artifact Listing Router (/api/projects)."""

from __future__ import annotations

from typing import List, Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from server.api.deps import ALLOWED_RFP_EXTENSIONS, ROOT_DIR, validate_extension, verify_internal_token
from server.core.registry import (
    collect_project_artifacts,
    ingest_uploaded_files,
    list_workspace_summaries,
    resolve_project_artifact_path,
    trigger_async_intake,
)
from server.shared.paths import validate_rfp_slug

router = APIRouter(
    prefix="/api/projects",
    tags=["projects"],
    dependencies=[Depends(verify_internal_token)],
)


@router.get("")
def list_projects() -> dict:
    return {"projects": list_workspace_summaries(ROOT_DIR)}


@router.post("/upload-rfp", status_code=201)
async def upload_rfp(
    rfp_id: str = Form(...),
    auto_run: bool = Form(True),
    file: Optional[UploadFile] = File(default=None),
    files: List[UploadFile] = File(default=[]),
) -> dict:
    uploads: List[UploadFile] = list(files or [])
    if file is not None:
        uploads.append(file)
    if not uploads:
        raise HTTPException(status_code=400, detail="At least one RFP document file is required.")

    file_pairs: List[Tuple[str, object]] = []
    for up in uploads:
        fname = up.filename or "rfp.md"
        validate_extension(fname, ALLOWED_RFP_EXTENSIONS)
        file_pairs.append((fname, up.file))

    try:
        clean_id = validate_rfp_slug(rfp_id)
        state = ingest_uploaded_files(ROOT_DIR, rfp_id=clean_id, files=file_pairs, append=False)
        if auto_run:
            trigger_async_intake(ROOT_DIR, clean_id)
            intake_status = "QUEUED"
        else:
            intake_status = state.intake_status
        return {
            "project": {
                "id": state.rfp_id,
                "name": state.rfp_id.upper(),
                "rfp_id": state.rfp_id,
                "source_filename": state.source_filename,
                "source_files": state.source_files,
                "intake_status": intake_status,
                "current_stage": state.current_stage.value,
                "qualification_decision": state.qualification_decision,
                "risk_acknowledged": state.risk_acknowledged,
                "folders": ["artifacts", "evidence", "input", "logs", "output"],
            }
        }
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{project_id}/artifacts")
def get_project_artifacts(project_id: str) -> dict:
    clean_id = validate_rfp_slug(project_id)
    return {"projectId": clean_id, "artifacts": collect_project_artifacts(ROOT_DIR, clean_id)}


@router.get("/{project_id}/artifacts/{filepath:path}")
def download_project_artifact(project_id: str, filepath: str) -> Response:
    try:
        clean_id = validate_rfp_slug(project_id)
        target = resolve_project_artifact_path(ROOT_DIR, clean_id, filepath)
        return FileResponse(path=str(target), filename=target.name)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
