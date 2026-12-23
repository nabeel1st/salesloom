"""Qualification, 3-Document Intake Review, Safe Patching & Evidence Router (/api/qualification)."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from engines.knowledge import KnowledgeNotBuilt, PackError
from engines.knowledge.suggestions import create_suggestion
from engines.qualifier import QualificationEngine, hook_validate_qualification
from server.api.deps import ROOT_DIR, verify_internal_token
from server.core.evidence import EvidenceVault
from server.core.permissions import is_allowed
from server.core.pipeline import BidPipeline
from server.core.state import StateManager, compute_sha256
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
    suggest_knowledge_update: bool = False  # the Gate 1 checkbox: queue this answer for admin review


class RecheckRequest(BaseModel):
    human_remarks: str = ""
    gap_resolutions: List[GapResolutionItem] = Field(default_factory=list)


def _read_optional_md(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def _proof_files(ws_dir: Path, req_id: str, requirement: str) -> List[dict]:
    """The latest proof the team uploaded for this requirement, sent with the request so the admin sees it."""
    from engines.knowledge.library import proof_record

    entries = [e for e in EvidenceVault(ws_dir).list_evidence() if e.get("requirement_id") == req_id]
    if not entries or not req_id:
        return []
    latest = entries[-1]
    source = ws_dir / str(latest.get("file_path") or "")
    if not source.is_file():
        return []
    record = proof_record({"proof_category": "other", "proof_label": "Proof"}, f"{req_id} {requirement}".strip())
    return [{"source": source, "file_name": latest.get("original_filename") or source.name, "record": record}]


def _suggest_knowledge_updates(authorization: Optional[str], rfp_id: str, answers: List[dict]) -> dict:
    """The Gate 1 checkbox: queues each answer (with the proof uploaded for that requirement) for admin review;
    company knowledge itself is unchanged until an admin approves and publishes. The answers are used for this
    RFP right away either way."""
    if not answers:
        return {"created": [], "skipped": None}
    from server.api.routes.auth import get_optional_user

    user = get_optional_user(authorization)
    if not user or not is_allowed(user.get("system_role"), "knowledge.suggestion.create"):
        return {"created": [], "skipped": "Your account may not send company knowledge requests."}
    ws_dir = ROOT_DIR / "workspaces" / rfp_id
    created = []
    for answer in answers:
        try:
            created.append(create_suggestion(author=user["email"], rfp_id=rfp_id, requirement=answer.get("requirement"),
                                             note=answer["note"],
                                             attachments=_proof_files(ws_dir, answer.get("req_id") or "",
                                                                      answer.get("text") or ""))["id"])
        except (ValueError, PackError) as exc:
            return {"created": created, "skipped": str(exc)}
    return {"created": created, "skipped": None}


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
        from engines.qualifier.core.sources import enriched_report

        qual_json = enriched_report(qual_path, ws_dir)  # exact RFP quotes and citations, cached per file version
        if isinstance(qual_json, dict) and qual_json.get("requirements"):
            from engines.qualifier.core.validator import verdict_of_report

            qual_json["recommendation"] = verdict_of_report(qual_json)  # the current rule, as Gate 1 applies it

    state = StateManager(ws_dir).load()
    return {
        "rfp_id": clean_id,
        "qualification_json": qual_json,
        "human_remarks": getattr(state, "human_remarks", "") or "",
        "evidence": EvidenceVault(ws_dir).list_evidence(),
    }


@router.post("/{rfp_id}/recheck")
def recheck_qualification(rfp_id: str, body: RecheckRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    """Re-runs Gate 1 with human gap responses & proofs; ticked answers are queued as company knowledge suggestions."""
    clean_id = validate_rfp_slug(rfp_id)
    ws_dir = ROOT_DIR / "workspaces" / clean_id
    if not ws_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Workspace '{clean_id}' not found.")

    resolutions_raw = [g.model_dump() for g in body.gap_resolutions]
    suggestions = _suggest_knowledge_updates(authorization, clean_id, [
        {"requirement": f"{g['req_id']} {g['requirement_text']}".strip(), "note": g["response_text"].strip(),
         "req_id": g["req_id"], "text": g["requirement_text"]}
        for g in resolutions_raw if g.get("suggest_knowledge_update") and str(g.get("response_text") or "").strip()
    ])

    try:
        res = QualificationEngine(ROOT_DIR).run(
            clean_id,
            human_remarks=body.human_remarks,
            gap_resolutions=resolutions_raw,
        )
    except KnowledgeNotBuilt as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    payload = get_qualification(clean_id)
    payload["rechecked"] = True
    payload["recommendation"] = res.recommendation
    payload["knowledge_suggestions"] = suggestions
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
            return {"status": "submitted", "entry": entry}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
