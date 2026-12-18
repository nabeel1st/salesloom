"""Deliverables & Export Domain Router (/api/deliverables)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from server.api.deps import (
    ALLOWED_EDIT_EXTENSIONS,
    ROOT_DIR,
    require_permission,
    resolve_safe_path,
    validate_extension,
    verify_internal_token,
)
from server.core.pipeline import BidPipeline
from server.core.schemas import WORKSPACE_FILE_DESCRIPTIONS
from server.core.state import StateManager

router = APIRouter(
    prefix="/api/deliverables",
    tags=["deliverables"],
    dependencies=[Depends(verify_internal_token)],
)


class UpdateArtifactRequest(BaseModel):
    content: str


@router.get("/{rfp_id}")
def list_deliverables(rfp_id: str) -> dict:
    try:
        pipeline = BidPipeline(root_dir=ROOT_DIR)
        artifacts = pipeline.get_workspace_artifacts(rfp_id)
        ws_dir = ROOT_DIR / "workspaces" / rfp_id
        sm = StateManager(ws_dir)
        state = sm.load()
        diffs = sm.compute_edit_diffs(state)
        outputs = []
        output_dir = ws_dir / "output"
        if output_dir.is_dir():
            for f in sorted(output_dir.iterdir()):
                if f.is_file():
                    outputs.append({"filename": f.name, "size_bytes": f.stat().st_size})
        return {
            "rfp_id": rfp_id,
            "artifacts": artifacts,
            "file_descriptions": {
                name: WORKSPACE_FILE_DESCRIPTIONS.get(name, f"Workspace artifact: {name}")
                for name in artifacts
            },
            "human_edit_diffs": diffs,
            "exports": outputs,
        }
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/{rfp_id}/{filename}")
def save_human_edit(rfp_id: str, filename: str, body: UpdateArtifactRequest) -> dict:
    validate_extension(filename, ALLOWED_EDIT_EXTENSIONS)
    ws_dir = ROOT_DIR / "workspaces" / rfp_id
    if not ws_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Workspace '{rfp_id}' not found.")

    target = resolve_safe_path(ws_dir / "artifacts", filename)
    target.write_text(body.content, encoding="utf-8")

    sm = StateManager(ws_dir)
    state = sm.load()
    diffs = sm.compute_edit_diffs(state)
    sm.append_event("HUMAN_ARTIFACT_EDITED", {"rfp_id": rfp_id, "filename": filename})
    return {"status": "saved", "filename": filename, "diff": diffs.get(filename, "")}


class ExportRequest(BaseModel):
    override_reason: str = ""


@router.post("/{rfp_id}/export")
def export_deliverables(rfp_id: str, body: Optional[ExportRequest] = None,
                        user: Dict[str, Any] = Depends(require_permission("proposal.export"))) -> dict:
    from engines.proposal import ExportBlocked

    try:
        outputs = BidPipeline(root_dir=ROOT_DIR).export_deliverables(
            rfp_id, override_reason=(body.override_reason if body else ""), actor=str(user.get("email") or "user"))
        return {"status": "exported", "outputs": outputs}
    except ExportBlocked as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "issues": exc.issues}) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{rfp_id}/download/{filename}")
def download_export(rfp_id: str, filename: str) -> FileResponse:
    output_dir = ROOT_DIR / "workspaces" / rfp_id / "output"
    target = resolve_safe_path(output_dir, filename)
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"Exported file '{filename}' not found.")
    return FileResponse(path=str(target), filename=target.name)
