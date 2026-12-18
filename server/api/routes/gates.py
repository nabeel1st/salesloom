"""Pipeline Gates & Orchestration Domain Router (/api/gates).

Gate 1 (QUALIFICATION) works as before. Once a bid is past Gate 1 (proposal stages), running a stage, approving a gate and
rolling back need a signed-in user whose role allows the `proposal.*` action (server/core/permissions.yaml)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from server.api.deps import ROOT_DIR, verify_internal_token
from server.core.pipeline import BidPipeline
from server.core.schemas import PipelineStage, normalize_pipeline_stage
from server.core.state import StateManager
from server.orchestrator.runner import OrchestratorRunner

router = APIRouter(
    prefix="/api/gates",
    tags=["gates"],
    dependencies=[Depends(verify_internal_token)],
)


class RunStageRequest(BaseModel):
    stage: Optional[str] = None
    auto_advance: bool = True


class AdvanceGateRequest(BaseModel):
    force_override: bool = False
    human_notes: str = ""


class RollbackGateRequest(BaseModel):
    target_stage: PipelineStage
    reason: str = ""


def _proposal_actor(rfp_id: str, authorization: Optional[str], action: str, stage: Optional[str] = None) -> str:
    """'' for Gate 1; for proposal stages, the signed-in user allowed to perform `action` (else 401/403)."""
    from server.api.routes.auth import get_optional_user
    from server.core.permissions import is_allowed

    try:
        current = StateManager(ROOT_DIR / "workspaces" / rfp_id).load().current_stage.value
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if (stage or current) == PipelineStage.QUALIFICATION.value:
        return ""
    user = get_optional_user(authorization)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in required.")
    if not is_allowed(user.get("system_role"), action):
        raise HTTPException(status_code=403, detail=f"Your account may not perform '{action}' (admin only).")
    return str(user.get("email") or user.get("name") or "user")


@router.post("/{rfp_id}/run-stage")
def run_stage(rfp_id: str, body: RunStageRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    try:
        normalized_stage = normalize_pipeline_stage(body.stage) if body.stage else None
        _proposal_actor(rfp_id, authorization, "proposal.generate", normalized_stage)
        return OrchestratorRunner(root_dir=ROOT_DIR).run_stage(
            rfp_id=rfp_id,
            stage=normalized_stage,
            auto_advance=body.auto_advance,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/{rfp_id}/advance")
def advance_gate(rfp_id: str, body: AdvanceGateRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    actor = _proposal_actor(rfp_id, authorization, "proposal.approve")
    try:
        state = BidPipeline(root_dir=ROOT_DIR).advance_gate(
            rfp_id=rfp_id,
            force_override=body.force_override,
            human_notes=body.human_notes,
            actor=actor,
        )
        if state.current_stage == PipelineStage.ANALYSIS:  # Gate 1 passed: generate the proposal automatically
            from server.api.routes.proposal import start_generation

            start_generation(rfp_id, actor or "gate1")
        return {"status": "advanced", "state": state.model_dump()}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{rfp_id}/rollback")
def rollback_gate(rfp_id: str, body: RollbackGateRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    _proposal_actor(rfp_id, authorization, "proposal.approve")
    try:
        state = BidPipeline(root_dir=ROOT_DIR).rollback_gate(
            rfp_id=rfp_id,
            target_stage=body.target_stage,
            reason=body.reason,
        )
        return {"status": "rolled_back", "state": state.model_dump()}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
