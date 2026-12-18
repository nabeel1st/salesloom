"""Per-stage handlers for OrchestratorRunner. Stage 1 is the Gate 1 qualifier; stages 2-5 are the proposal engine."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List

from server.core.schemas import PipelineStage, WorkspaceState
from server.core.state import StateManager

if TYPE_CHECKING:
    from server.orchestrator.runner import OrchestratorRunner


@dataclass
class StageExecutionContext:
    rfp_id: str
    workspace_abs: Path
    artifacts_abs: Path
    sm: StateManager
    state: WorkspaceState
    use_openclaw: bool
    usage_acc: Dict[str, Any]


def _run_qualification(runner: OrchestratorRunner, ctx: StageExecutionContext) -> List[str]:
    from engines.qualifier import QualificationEngine
    from engines.qualifier.core.doc_reader import DocReader

    if DocReader.resolve_cached_markdown_path(ctx.workspace_abs) is None:
        in_dir = ctx.workspace_abs / "input"
        has_inputs = in_dir.is_dir() and any(p.is_file() for p in in_dir.iterdir())
        if not has_inputs:
            raise ValueError("Cannot run QUALIFICATION: no solicitation files or cached pages found in workspace.")

    has_custom_invoker = (
        getattr(runner._invoke_openclaw_agent, "__func__", None)
        is not type(runner)._invoke_openclaw_agent
    )
    engine = QualificationEngine(
        root_dir=runner.root_dir,
        groq_client=runner.groq_client,
        driver="openclaw" if ctx.use_openclaw else "groq-direct",
        openclaw_agent_id=runner.agent_ids["qualifier"],
        openclaw_invoker=runner._invoke_openclaw_agent if has_custom_invoker else None,
    )
    res = engine.run(
        ctx.rfp_id,
        state_manager=ctx.sm,
        state=ctx.state,
        usage_acc=ctx.usage_acc,
    )
    if getattr(res, "model_used", None):
        ctx.usage_acc["model"] = res.model_used
    return list(res.artifacts_written)


# ------------------------------------------------------------------ Module 2: proposal generation (engines/proposal)

def _proposal_step(runner: OrchestratorRunner, ctx: StageExecutionContext, step: Callable[..., Dict[str, Any]],
                   artifacts: List[str]) -> List[str]:
    import engines.proposal as proposal

    ai = proposal.Ai(call=runner.proposal_ai_call)
    step(ctx.workspace_abs, proposal.load_knowledge(), ai)
    _add_usage(ctx.usage_acc, ai.usage)
    return [name for name in artifacts if (ctx.artifacts_abs / name).is_file()]


def _add_usage(acc: Dict[str, Any], usage: Dict[str, Any]) -> None:
    for key in ("calls", "prompt_tokens", "completion_tokens", "total_tokens"):
        acc[key] = acc.get(key, 0) + int(usage.get(key, 0))
    if usage.get("models"):
        acc["model"] = ", ".join(usage["models"])


def _run_requirements(runner: OrchestratorRunner, ctx: StageExecutionContext) -> List[str]:
    """Stage 2: RFP package, RFP index, requirement mapping and the plan draft (then auto-advance to Gate 2)."""
    import engines.proposal as proposal

    return _proposal_step(runner, ctx, proposal.prepare, ["02_compliance_matrix.md", "03_proposal_plan.md"])


def _run_replan(runner: OrchestratorRunner, ctx: StageExecutionContext) -> List[str]:
    """Gate 2 'Run': re-make the plan draft from the current requirements (bid inputs are kept)."""
    import engines.proposal as proposal

    return _proposal_step(runner, ctx, lambda ws, kn, ai: proposal.make_plan(ws, kn, ai), ["03_proposal_plan.md"])


def _run_writing(runner: OrchestratorRunner, ctx: StageExecutionContext) -> List[str]:
    """Stage 4: write every section not edited or approved by a person, then check (then auto-advance to Gate 3)."""
    import engines.proposal as proposal

    return _proposal_step(runner, ctx, proposal.draft, ["04_checks.md"])


def _run_review_checks(runner: OrchestratorRunner, ctx: StageExecutionContext) -> List[str]:
    """Gate 3 'Run': re-run the checks (re-finding answered requirements in sections people edited)."""
    import engines.proposal as proposal

    return _proposal_step(runner, ctx, proposal.run_checks, ["04_checks.md"])


STAGE_HANDLERS: Dict[PipelineStage, Callable[[OrchestratorRunner, StageExecutionContext], List[str]]] = {
    PipelineStage.QUALIFICATION: _run_qualification,
    PipelineStage.ANALYSIS: _run_requirements,
    PipelineStage.MASTER_PLAN: _run_replan,
    PipelineStage.DRAFTING: _run_writing,
    PipelineStage.FINAL_REVIEW: _run_review_checks,
}
