"""Pipeline stage runner: the Gate 1 qualifier and the Module 2 proposal engine (Groq)."""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any, Dict, Optional

from server.core.env import load_dotenv_file
from server.core.pipeline import BidPipeline
from server.core.schemas import (
    PipelineStage,
    StageRunRecord,
    StageRunStatus,
    normalize_pipeline_stage,
)
from server.core.state import StateManager
from server.llm.groq_client import DEFAULT_GROQ_MODEL, GroqClient
from server.orchestrator.stage_handlers import STAGE_HANDLERS, StageExecutionContext
from server.shared.io import load_yaml_safe


class OrchestratorRunner:
    """Runs the handler for a stage with telemetry, stage-run records and auto-advance of work stages."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir.resolve()
        load_dotenv_file(self.root_dir)
        self.global_cfg = load_yaml_safe(self.root_dir / "config.yaml")
        self.cfg = load_yaml_safe(self.root_dir / "server" / "orchestrator" / "config.yaml")

        llm_cfg = self.global_cfg.get("llm", {})
        orch_cfg = self.cfg.get("orchestrator", {})
        self.model = (
            os.environ.get("GROQ_MODEL", "").strip()
            or str((llm_cfg.get("modules") or {}).get("module2_analysis") or orch_cfg.get("model")
                   or llm_cfg.get("default_model") or DEFAULT_GROQ_MODEL).strip()
        )
        self.tier_profile = (
            os.environ.get("GROQ_TIER_PROFILE", "").strip()
            or str(llm_cfg.get("tier_profile") or orch_cfg.get("tier_profile") or "developer").strip()
        ).lower()
        self.timeout_seconds = int(orch_cfg.get("agent_timeout_seconds", 300))
        self.groq_client = GroqClient(root_dir=self.root_dir, model=self.model, timeout_seconds=self.timeout_seconds)
        # Module 2 AI calls (engines/proposal); None = Groq. Tests set a fake (model, system, user, max_tokens, temperature).
        self.proposal_ai_call = None
        # After the RFP analysis, approve the recommended plan and write the proposal in the same run (no Gate 2 stop).
        from engines.proposal.store import config as proposal_config
        self.proposal_auto_write = bool(proposal_config().get("auto_write", True))

    def _new_usage_acc(self) -> Dict[str, Any]:
        return {
            "provider": "groq",
            "model": self.model,
            "tier_profile": self.tier_profile,
            "calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "retries": 0,
            "latency_ms": 0,
        }

    def run_stage(
        self,
        rfp_id: str,
        stage: Optional[str] = None,
        auto_advance: bool = True,
    ) -> Dict[str, Any]:
        """Runs the current/requested stage, updates stage_runs, and auto-advances work stages."""
        workspace_abs = (self.root_dir / "workspaces" / rfp_id).resolve()
        artifacts_abs = workspace_abs / "artifacts"
        sm = StateManager(workspace_abs)
        state = sm.load()

        target_stage = PipelineStage(normalize_pipeline_stage(stage)) if stage else state.current_stage
        if target_stage == PipelineStage.COMPLETED:
            return {
                "rfp_id": rfp_id,
                "stage": target_stage.value,
                "next_stage": target_stage.value,
                "auto_advanced": False,
                "workspace": str(workspace_abs),
                "artifacts_produced": [],
            }

        run_rec = state.stage_runs.get(target_stage.value, StageRunRecord())
        run_rec.status = StageRunStatus.RUNNING
        run_rec.started_at = datetime.now(timezone.utc).isoformat()
        run_rec.completed_at = None
        run_rec.error = None
        run_rec.attempts += 1
        state.stage_runs[target_stage.value] = run_rec
        sm.save(state)
        sm.append_event("STAGE_STARTED", {"rfp_id": rfp_id, "stage": target_stage.value, "attempt": run_rec.attempts})

        usage_acc = self._new_usage_acc()
        ctx = StageExecutionContext(
            rfp_id=rfp_id,
            workspace_abs=workspace_abs,
            artifacts_abs=artifacts_abs,
            sm=sm,
            state=state,
            usage_acc=usage_acc,
        )

        try:
            handler = STAGE_HANDLERS.get(target_stage)
            produced = handler(self, ctx) if handler else []

            is_gate = target_stage in BidPipeline.HUMAN_GATES
            run_rec.status = StageRunStatus.AWAITING_GATE if is_gate else StageRunStatus.COMPLETED
            run_rec.completed_at = datetime.now(timezone.utc).isoformat()
            run_rec.artifacts = produced
            run_rec.error = None
            run_rec.token_usage = usage_acc
            state.stage_runs[target_stage.value] = run_rec

            sm.snapshot_artifacts(state)
            sm.save(state)
            sm.append_event(
                "STAGE_COMPLETED",
                {"rfp_id": rfp_id, "stage": target_stage.value, "artifacts": produced, "awaiting_gate": is_gate,
                 "token_usage": usage_acc},
            )

            did_auto_advance = False
            next_stage = state.current_stage.value
            if auto_advance and target_stage in BidPipeline.AUTO_ADVANCE_STAGES and state.current_stage == target_stage:
                updated_state = BidPipeline(root_dir=self.root_dir).auto_advance_work_stage(
                    rfp_id=rfp_id, completed_stage=target_stage
                )
                did_auto_advance = True
                next_stage = updated_state.current_stage.value

            if (self.proposal_auto_write and target_stage == PipelineStage.ANALYSIS
                    and next_stage == PipelineStage.MASTER_PLAN.value):
                BidPipeline(root_dir=self.root_dir).advance_gate(
                    rfp_id, actor="system", human_notes="Recommended plan approved automatically (auto_write)")
                drafted = self.run_stage(rfp_id, auto_advance=auto_advance)
                next_stage = drafted["next_stage"]
                for key in ("calls", "prompt_tokens", "completion_tokens", "total_tokens"):
                    if isinstance(usage_acc.get(key), (int, float)):
                        usage_acc[key] += (drafted.get("token_usage") or {}).get(key) or 0
                produced = produced + drafted.get("artifacts_produced", [])

            return {
                "rfp_id": rfp_id,
                "stage": target_stage.value,
                "next_stage": next_stage,
                "auto_advanced": did_auto_advance,
                "awaiting_gate": is_gate,
                "model": usage_acc["model"],
                "token_usage": usage_acc,
                "workspace": str(workspace_abs),
                "artifacts_produced": produced,
            }
        except Exception as exc:
            run_rec.status = StageRunStatus.FAILED
            run_rec.completed_at = datetime.now(timezone.utc).isoformat()
            run_rec.error = str(exc)
            state.stage_runs[target_stage.value] = run_rec
            sm.save(state)
            sm.append_event("STAGE_FAILED", {"rfp_id": rfp_id, "stage": target_stage.value, "error": str(exc)})
            raise
