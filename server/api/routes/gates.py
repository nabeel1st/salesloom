"""Pipeline Gates & Orchestration Domain Router (/api/gates)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from server.api.deps import ROOT_DIR, verify_internal_token
from server.core.pipeline import BidPipeline
from server.core.schemas import PipelineStage, normalize_pipeline_stage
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


@router.post("/{rfp_id}/run-stage")
def run_stage(rfp_id: str, body: RunStageRequest) -> dict:
    try:
        normalized_stage = normalize_pipeline_stage(body.stage) if body.stage else None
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
def advance_gate(rfp_id: str, body: AdvanceGateRequest) -> dict:
    try:
        state = BidPipeline(root_dir=ROOT_DIR).advance_gate(
            rfp_id=rfp_id,
            force_override=body.force_override,
            human_notes=body.human_notes,
        )
        return {"status": "advanced", "state": state.model_dump()}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{rfp_id}/rollback")
def rollback_gate(rfp_id: str, body: RollbackGateRequest) -> dict:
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
