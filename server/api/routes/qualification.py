"""Qualification, 3-Document Intake Review, Safe Patching & Evidence Router (/api/qualification)."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from server.api.deps import ROOT_DIR, verify_internal_token
from server.core.evidence import EvidenceVault
from server.core.pipeline import BidPipeline
from server.core.state import StateManager, compute_sha256
from engines.qualifier import QualificationEngine, hook_validate_qualification
from engines.rag import record_verified_capabilities_to_kb
from server.shared.paths import is_safe_subpath, validate_rfp_slug

router = APIRouter(
    prefix="/api/qualification",
    tags=["qualification"],
    dependencies=[Depends(verify_internal_token)],
)

ALLOWED_PATCH_FILES = {
    "01_overview_and_gaps.md",
}


class ApplyPatchRequest(BaseModel):
    target_file: str
    replace_text: str
    find_text: Optional[str] = None
    summary: str = ""


class GapResolutionItem(BaseModel):
    req_id: str = ""
    requirement_text: str = ""
    response_text: str = ""
    save_to_company_profile: bool = True


class RecheckRequest(BaseModel):
    human_remarks: str = ""
    gap_resolutions: List[GapResolutionItem] = Field(default_factory=list)


def _read_optional_md(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


@router.get("/{rfp_id}")
def get_qualification(rfp_id: str) -> dict:
    clean_id = validate_rfp_slug(rfp_id)
    ws_dir = ROOT_DIR / "workspaces" / clean_id
    if not ws_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Workspace '{clean_id}' not found.")

    artifacts_dir = ws_dir / "artifacts"
    qual_json = None
    qual_path = artifacts_dir / "01_qualification.json"
    if qual_path.is_file():
        qual_json = json.loads(qual_path.read_text(encoding="utf-8"))

    state = StateManager(ws_dir).load()
    return {
        "rfp_id": clean_id,
        "overview_markdown": _read_optional_md(artifacts_dir / "01_overview_and_gaps.md"),
        "qualification_json": qual_json,
        "human_remarks": getattr(state, "human_remarks", "") or "",
        "evidence": EvidenceVault(ws_dir).list_evidence(),
    }


@router.post("/{rfp_id}/recheck")
def recheck_qualification(rfp_id: str, body: RecheckRequest) -> dict:
    """Re-runs Gate 1 Qualification with human gap responses & proofs, updating Company Profile when requested."""
    clean_id = validate_rfp_slug(rfp_id)
    ws_dir = ROOT_DIR / "workspaces" / clean_id
    if not ws_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Workspace '{clean_id}' not found.")

    resolutions_raw = [g.model_dump() for g in body.gap_resolutions]
    to_persist = [g for g in resolutions_raw if g.get("save_to_company_profile") and str(g.get("response_text") or "").strip()]
    profile_sync_info = (
        record_verified_capabilities_to_kb(ROOT_DIR, to_persist, rfp_id=clean_id)
        if to_persist
        else {"added_count": 0, "kb_synced": False}
    )

    try:
        res = QualificationEngine(ROOT_DIR).run(
            clean_id,
            human_remarks=body.human_remarks,
            gap_resolutions=resolutions_raw,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    payload = get_qualification(clean_id)
    payload["rechecked"] = True
    payload["recommendation"] = res.recommendation
    payload["profile_updated_count"] = int(profile_sync_info.get("added_count", 0))
    payload["kb_synced"] = bool(profile_sync_info.get("kb_synced", False))
    return payload


@router.post("/{rfp_id}/apply-patch")
def apply_qualification_patch(rfp_id: str, body: ApplyPatchRequest) -> dict:
    """Applies a user-approved Chat fix safely to an allowlisted qualification Markdown artifact."""
    clean_id = validate_rfp_slug(rfp_id)
    ws_dir = (ROOT_DIR / "workspaces" / clean_id).resolve()
    if not ws_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Workspace '{clean_id}' not found.")

    target_name = Path(body.target_file.strip()).name
    if target_name not in ALLOWED_PATCH_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Target '{target_name}' is not an editable qualification deliverable.",
        )

    target_path = is_safe_subpath(ws_dir / "artifacts", target_name)
    sm = StateManager(ws_dir)
    state = sm.load()
    sm.snapshot_artifacts(state)

    existing = _read_optional_md(target_path)
    before_hash = compute_sha256(target_path) if target_path.is_file() else ""
    find_str = (body.find_text or "").strip()

    if find_str and find_str in existing:
        updated = existing.replace(find_str, body.replace_text, 1)
    elif find_str and not existing:
        updated = body.replace_text.strip() + "\n"
    elif find_str:
        # Append clearly if exact anchor drifted after earlier human edits
        updated = existing.rstrip() + "\n\n" + body.replace_text.strip() + "\n"
    else:
        updated = existing.rstrip() + "\n\n" + body.replace_text.strip() + "\n"

    target_path.write_text(updated, encoding="utf-8")
    after_hash = compute_sha256(target_path)
    state.artifact_hashes[target_name] = after_hash
    sm.save(state)
    sm.append_event(
        "CHAT_PATCH_APPLIED",
        {
            "rfp_id": clean_id,
            "target_file": target_name,
            "summary": body.summary,
            "before_sha256": before_hash,
            "after_sha256": after_hash,
        },
    )
    hook_validate_qualification({"workspace": str(ws_dir)})

    return {
        "status": "applied",
        "rfp_id": clean_id,
        "target_file": target_name,
        "summary": body.summary,
        "updated_markdown": updated,
    }


@router.get("/{rfp_id}/evidence")
def list_evidence(rfp_id: str) -> dict:
    clean_id = validate_rfp_slug(rfp_id)
    ws_dir = ROOT_DIR / "workspaces" / clean_id
    if not ws_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Workspace '{clean_id}' not found.")
    return {"rfp_id": clean_id, "evidence": EvidenceVault(ws_dir).list_evidence()}


@router.post("/{rfp_id}/evidence")
async def upload_evidence(
    rfp_id: str,
    req_id: str = Form(...),
    submitter: str = Form("Bid Team"),
    note: str = Form(""),
    save_to_profile: bool = Form(True),
    file: UploadFile = File(...),
) -> dict:
    clean_id = validate_rfp_slug(rfp_id)
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir) / Path(file.filename or "evidence.bin").name
        with open(tmp_path, "wb") as out:
            shutil.copyfileobj(file.file, out)
        try:
            entry = BidPipeline(root_dir=ROOT_DIR).submit_requirement_evidence(
                rfp_id=clean_id,
                req_id=req_id,
                src_file=tmp_path,
                submitter=submitter,
                note=note,
            )
            if save_to_profile:
                record_verified_capabilities_to_kb(
                    ROOT_DIR,
                    [
                        {
                            "req_id": req_id,
                            "response_text": (note.strip() or f"Supporting proof uploaded: {file.filename}"),
                            "proof_filename": file.filename or "proof",
                        }
                    ],
                    rfp_id=clean_id,
                )
            return {"status": "submitted", "entry": entry}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
