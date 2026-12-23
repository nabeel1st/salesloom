"""Proposal generation API (/api/proposal/{rfp_id}). Every route needs a signed-in user whose role allows the
`proposal.*` action (server/core/permissions.yaml). Long stage runs are background jobs: start with POST /run, poll GET /job."""

from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import engines.proposal as proposal
from engines.proposal.plan import EMPTY_INPUTS
from server.api.deps import ROOT_DIR, require_permission, verify_internal_token
from server.core.schemas import PipelineStage
from server.core.state import StateManager
from server.shared.paths import validate_rfp_slug

router = APIRouter(prefix="/api/proposal", tags=["proposal"], dependencies=[Depends(verify_internal_token)])

_JOBS: Dict[str, Dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()


def _workspace(rfp_id: str):
    try:
        ws = ROOT_DIR / "workspaces" / validate_rfp_slug(rfp_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not (ws / "state.json").is_file():
        raise HTTPException(status_code=404, detail=f"Bid workspace '{rfp_id}' not found.")
    return ws


def _actor(user: Dict[str, Any]) -> str:
    return str(user.get("email") or user.get("name") or "user")


def _call(fn, *args, **kwargs):
    """Engine errors as HTTP errors."""
    try:
        return fn(*args, **kwargs)
    except proposal.ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except proposal.ExportBlocked as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "issues": exc.issues}) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Not found: {exc}") from exc
    except ValueError as exc:  # includes ProposalNotReady
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def _stage(ws) -> str:
    return StateManager(ws).load().current_stage.value


# ------------------------------------------------------------------ overview, requirements, plan, inputs

@router.get("")
def list_proposals(user=Depends(require_permission("proposal.read"))) -> dict:
    """Every bid past Gate 1, newest first, with its proposal progress."""
    root = ROOT_DIR / "workspaces"
    items = []
    for ws in root.iterdir() if root.is_dir() else []:
        if not (ws / "state.json").is_file():
            continue
        try:
            state = StateManager(ws).load()
        except Exception:  # a damaged workspace must not hide the others
            continue
        stage = state.current_stage.value
        if stage == "QUALIFICATION":
            continue
        items.append({"rfp_id": ws.name, "stage": stage, "updated_at": state.updated_at,
                      "job": (_JOBS.get(ws.name) or {}).get("status"), **proposal.summary(ws)})
    items.sort(key=lambda i: str(i.get("updated_at") or ""), reverse=True)
    return {"proposals": items}


@router.get("/jobs")
def list_running_jobs(user=Depends(require_permission("proposal.read"))) -> dict:
    """Proposal jobs running now, with live progress: light enough to poll from every page (sidebar badge, strips)."""
    from server.shared.io import read_json_safe

    jobs = []
    for rfp_id, job in list(_JOBS.items()):
        if job.get("status") != "running":
            continue
        report = read_json_safe(ROOT_DIR / "workspaces" / rfp_id / "artifacts" / "01_qualification.json", {}) or {}
        jobs.append({"rfp_id": rfp_id, "stage": job.get("stage"), "title": report.get("project_title") or rfp_id,
                     "progress": proposal.progress.get(ROOT_DIR / "workspaces" / rfp_id)})
    return {"jobs": jobs}


@router.get("/{rfp_id}")
def get_overview(rfp_id: str, user=Depends(require_permission("proposal.read"))) -> dict:
    ws = _workspace(rfp_id)
    return {**proposal.overview(ws), "stage": _stage(ws), "job": _job_view(rfp_id)}


@router.get("/{rfp_id}/requirements")
def get_requirements(rfp_id: str, user=Depends(require_permission("proposal.read"))) -> dict:
    store = proposal.Store(_workspace(rfp_id))
    package = store.read("rfp_package.json")
    if package is None:
        raise HTTPException(status_code=404, detail="Requirements are extracted in stage 2; run it first.")
    rows = {r["requirement_id"]: r for r in (store.read("matrix.json") or {}).get("rows", [])}
    plan = store.read("plan.json") or {"sections": []}
    where = {}
    for section in plan["sections"]:
        for rid in section.get("requirement_ids") or []:
            where.setdefault(rid, []).append(section["id"])
    from engines.proposal.citations import requirement_citations

    cites = requirement_citations(package)
    return {"stats": package["stats"], "tender": package["tender"], "evaluation": package["evaluation"],
            "submission": package["submission"],
            "requirements": [{**r, "cite": cites.get(r["id"]), "support": rows.get(r["id"], {}).get("support"),
                              "needs": rows.get(r["id"], {}).get("needs"),
                              "cards": rows.get(r["id"], {}).get("cards", []), "sections": where.get(r["id"], [])}
                             for r in package["requirements"]]}


class RequirementBody(BaseModel):
    text: Optional[str] = None
    type: Optional[str] = None
    priority: Optional[str] = None
    page: Optional[str] = None
    not_applicable: Optional[bool] = None
    reason: Optional[str] = None


@router.post("/{rfp_id}/requirements")
def add_requirement(rfp_id: str, body: RequirementBody, user=Depends(require_permission("proposal.edit"))) -> dict:
    return _call(proposal.add_requirement, _workspace(rfp_id), body.model_dump(exclude_none=True))


@router.patch("/{rfp_id}/requirements/{req_id}")
def edit_requirement(rfp_id: str, req_id: str, body: RequirementBody, user=Depends(require_permission("proposal.edit"))) -> dict:
    return _call(proposal.update_requirement, _workspace(rfp_id), req_id, body.model_dump(exclude_none=True))


@router.get("/{rfp_id}/plan")
def get_plan(rfp_id: str, user=Depends(require_permission("proposal.read"))) -> dict:
    plan = proposal.Store(_workspace(rfp_id)).read("plan.json")
    if plan is None:
        raise HTTPException(status_code=404, detail="The plan is made in stage 2; run it first.")
    return plan


class PlanBody(BaseModel):
    sections: Optional[List[Dict[str, Any]]] = None
    win_themes: Optional[List[str]] = None
    brief: Optional[Dict[str, Any]] = None


@router.put("/{rfp_id}/plan")
def put_plan(rfp_id: str, body: PlanBody, user=Depends(require_permission("proposal.edit"))) -> dict:
    ws = _workspace(rfp_id)
    if _stage(ws) != "MASTER_PLAN":
        raise HTTPException(status_code=400, detail="The plan can be changed at Gate 2 only (roll back to change it later).")
    return _call(proposal.update_plan, ws, body.model_dump(exclude_none=True))


@router.get("/{rfp_id}/inputs")
def get_inputs(rfp_id: str, user=Depends(require_permission("proposal.read"))) -> dict:
    store = proposal.Store(_workspace(rfp_id))
    return {"inputs": store.read("bid_inputs.json") or EMPTY_INPUTS,
            "needed": (store.read("plan.json") or {}).get("inputs_needed", [])}


@router.put("/{rfp_id}/inputs")
def put_inputs(rfp_id: str, body: Dict[str, Any], user=Depends(require_permission("proposal.edit"))) -> dict:
    ws = _workspace(rfp_id)
    inputs = _call(proposal.save_inputs, ws, body)
    store = proposal.Store(ws)
    if store.read("plan.json") is not None and store.read("checks.json") is not None:
        _call(proposal.run_checks, ws, proposal.load_knowledge())  # rebuilds the price schedule from the new prices
    return {"inputs": inputs, "missing": proposal.gate_problems(ws, "MASTER_PLAN") if _stage(ws) == "MASTER_PLAN" else []}


# ------------------------------------------------------------------ stage runs (background jobs)

class RunBody(BaseModel):
    stage: Optional[str] = None


def _phases(stage: str) -> List[str]:
    """The progress phases a job runs (see engines/proposal/progress.py), for the UI's progress bar."""
    if stage == "ANALYSIS":  # with auto_write the analysis goes on to write the proposal in the same job
        return ["read", "map", "plan"] + (["write", "check"] if proposal.config().get("auto_write", True) else [])
    return {"MASTER_PLAN": ["plan"], "DRAFTING": ["write", "check"], "FINAL_REVIEW": ["check"],
            "UPDATE": ["write", "check"]}.get(stage, [])


def _job_view(rfp_id: str) -> Optional[Dict[str, Any]]:
    """The job record plus, while it runs, its live progress ({percent, label, done, total})."""
    job = _JOBS.get(rfp_id)
    if job is None:
        return None
    running = job.get("status") == "running"
    return {**job, "progress": proposal.progress.get(ROOT_DIR / "workspaces" / rfp_id) if running else None}


def _start_job(rfp_id: str, stage: str, user: Dict[str, Any], fn) -> dict:
    """Runs `fn()` in the background; one job per bid at a time."""
    with _JOBS_LOCK:
        if (_JOBS.get(rfp_id) or {}).get("status") == "running":
            raise HTTPException(status_code=409, detail="A proposal job is already running for this bid.")
        job = {"status": "running", "stage": stage, "started_by": _actor(user), "error": None, "result": None}
        _JOBS[rfp_id] = job
    ws = ROOT_DIR / "workspaces" / rfp_id
    proposal.progress.start(ws, _phases(stage))

    def work() -> None:
        try:
            job["result"] = fn()
            job["status"] = "done"
        except Exception as exc:  # reported to the UI; the stage record holds it too
            job["status"], job["error"] = "failed", str(exc)
        finally:
            proposal.progress.finish(ws)

    threading.Thread(target=work, name=f"proposal-{rfp_id}", daemon=True).start()
    return job


def start_generation(rfp_id: str, actor: str) -> None:
    """Starts generating the proposal right after Gate 1 (nothing to do if a job is already running)."""
    from server.orchestrator.runner import OrchestratorRunner

    try:
        _start_job(rfp_id, "ANALYSIS", {"email": actor},
                   lambda: OrchestratorRunner(root_dir=ROOT_DIR).run_stage(rfp_id=rfp_id))
    except HTTPException:
        pass


@router.post("/{rfp_id}/run")
def run_stage(rfp_id: str, body: RunBody, user=Depends(require_permission("proposal.generate"))) -> dict:
    from server.orchestrator.runner import OrchestratorRunner

    ws = _workspace(rfp_id)
    stage = body.stage or _stage(ws)
    if stage in ("QUALIFICATION", "COMPLETED"):
        raise HTTPException(status_code=400, detail=f"Stage {stage} is not a proposal stage.")
    return _start_job(rfp_id, stage, user, lambda: OrchestratorRunner(root_dir=ROOT_DIR).run_stage(rfp_id=rfp_id, stage=stage))


class UpdateBody(BaseModel):
    instruction: str = ""


@router.post("/{rfp_id}/update")
def update_proposal(rfp_id: str, body: UpdateBody, user=Depends(require_permission("proposal.generate"))) -> dict:
    """Rewrites the whole proposal (optionally following an instruction) and returns it to review.
    Before anything is written, it generates the proposal instead."""
    from server.core.pipeline import BidPipeline
    from server.orchestrator.runner import OrchestratorRunner

    ws = _workspace(rfp_id)
    stage = _stage(ws)
    if stage == "QUALIFICATION":
        raise HTTPException(status_code=400, detail="This bid has not passed Gate 1.")
    if stage in ("ANALYSIS", "MASTER_PLAN"):
        return _start_job(rfp_id, stage, user, lambda: OrchestratorRunner(root_dir=ROOT_DIR).run_stage(rfp_id=rfp_id))
    if stage == "COMPLETED":
        BidPipeline(root_dir=ROOT_DIR).rollback_gate(rfp_id, PipelineStage.FINAL_REVIEW, reason=f"Update by {_actor(user)}")
    return _start_job(rfp_id, "UPDATE", user, lambda: proposal.rewrite_all(ws, instruction=body.instruction.strip(),
                                                                          actor=_actor(user)))


@router.delete("/{rfp_id}")
def delete_proposal(rfp_id: str, user=Depends(require_permission("proposal.delete"))) -> dict:
    from server.core.pipeline import BidPipeline

    _workspace(rfp_id)
    if (_JOBS.get(rfp_id) or {}).get("status") == "running":
        raise HTTPException(status_code=409, detail="A proposal job is running for this bid; wait for it to finish.")
    state = _call(BidPipeline(root_dir=ROOT_DIR).delete_proposal, rfp_id, actor=_actor(user))
    _JOBS.pop(rfp_id, None)
    return {"status": "deleted", "stage": state.current_stage.value}


@router.get("/{rfp_id}/job")
def get_job(rfp_id: str, user=Depends(require_permission("proposal.read"))) -> dict:
    _workspace(rfp_id)
    return _job_view(rfp_id) or {"status": "idle"}


# ------------------------------------------------------------------ sections and checks

@router.get("/{rfp_id}/sections/{section_id}")
def get_section(rfp_id: str, section_id: str, user=Depends(require_permission("proposal.read"))) -> dict:
    store = proposal.Store(_workspace(rfp_id))
    section = store.section(section_id)
    if section is None:
        raise HTTPException(status_code=404, detail=f"Section {section_id} has not been written yet.")
    issues = [i for i in (store.read("checks.json") or {}).get("issues", []) if i.get("section_id") == section_id]
    history = [{k: v for k, v in h.items() if k != "markdown"} for h in store.history(section_id)]
    return {**section, "issues": issues, "history": history}


class SectionEdit(BaseModel):
    markdown: str
    base_version: Optional[int] = None


def _ai_or_none():
    """The AI re-finds answered requirements in edited text; without a Groq key the edit is still saved and checked."""
    from server.llm.groq_client import GroqClient

    return proposal.Ai() if GroqClient(ROOT_DIR).is_configured() else None


@router.put("/{rfp_id}/sections/{section_id}")
def edit_section(rfp_id: str, section_id: str, body: SectionEdit, user=Depends(require_permission("proposal.edit"))) -> dict:
    ws = _workspace(rfp_id)
    if _stage(ws) not in ("DRAFTING", "FINAL_REVIEW", "COMPLETED"):
        raise HTTPException(status_code=400, detail="Sections can be edited after they are written (stage 4 onwards).")
    return _call(proposal.edit_section, ws, section_id, body.markdown, actor=_actor(user), base_version=body.base_version,
                 knowledge=proposal.load_knowledge(), ai=_ai_or_none())


class Regenerate(BaseModel):
    instruction: str = ""


@router.post("/{rfp_id}/sections/{section_id}/regenerate")
def regenerate_section(rfp_id: str, section_id: str, body: Regenerate,
                       user=Depends(require_permission("proposal.generate"))) -> dict:
    ws = _workspace(rfp_id)
    if _stage(ws) not in ("DRAFTING", "FINAL_REVIEW"):
        raise HTTPException(status_code=400, detail="Sections can be regenerated during writing and review only.")
    return _call(proposal.regenerate_section, ws, section_id, instruction=body.instruction, actor=_actor(user),
                 knowledge=proposal.load_knowledge())


class DiagramImages(BaseModel):
    images: Dict[str, str] = {}   # diagram id -> PNG as base64 (or a data: URL), drawn by the app from the section's Mermaid
    errors: Dict[str, str] = {}   # diagram id -> why the app could not draw it


@router.put("/{rfp_id}/sections/{section_id}/diagrams")
def put_diagram_images(rfp_id: str, section_id: str, body: DiagramImages,
                       user=Depends(require_permission("proposal.edit"))) -> dict:
    """The app draws the Solution Diagrams in the browser and stores the images here for the Word export."""
    return _call(proposal.save_diagram_images, _workspace(rfp_id), section_id, body.images, body.errors)


@router.post("/{rfp_id}/sections/{section_id}/approve")
def approve_section(rfp_id: str, section_id: str, user=Depends(require_permission("proposal.approve"))) -> dict:
    return _call(proposal.approve_section, _workspace(rfp_id), section_id, actor=_actor(user))


@router.get("/{rfp_id}/checks")
def get_checks(rfp_id: str, user=Depends(require_permission("proposal.read"))) -> dict:
    checks = proposal.Store(_workspace(rfp_id)).read("checks.json")
    if checks is None:
        raise HTTPException(status_code=404, detail="Checks run after sections are written.")
    return checks


class ExportBody(BaseModel):
    override_reason: str = ""


@router.post("/{rfp_id}/export")
def export(rfp_id: str, body: ExportBody, user=Depends(require_permission("proposal.export"))) -> dict:
    from server.core.pipeline import BidPipeline

    _workspace(rfp_id)
    return _call(BidPipeline(root_dir=ROOT_DIR).export_deliverables, rfp_id, override_reason=body.override_reason,
                 actor=_actor(user))
