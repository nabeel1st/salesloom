"""Deterministic pipeline controller with human gates, auto-advancing work stages, rollback, and hooks."""

from __future__ import annotations

import importlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from server.core.evidence import EvidenceVault
from server.core.schemas import (
    PIPELINE_STAGE_CATALOG,
    CoreConfig,
    GateAuditEntry,
    GlobalConfig,
    ParsedDocument,
    PipelineStage,
    StageRunRecord,
    StageRunStatus,
    WorkspaceState,
)
from server.core.state import StateManager, compute_sha256
from server.shared.io import load_yaml_safe
from server.shared.paths import sanitize_filename, validate_rfp_slug


def _load_yaml(path: Path) -> Dict[str, Any]:
    return load_yaml_safe(path)


def report_verdict(report_path: Path) -> str:
    """The verdict of a qualification report under the current rule (recomputed from its requirements, so an older
    report follows it without re-qualifying); its stored recommendation when it lists none; "" when unreadable."""
    from engines.qualifier.core.validator import verdict_of_report

    try:
        report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(report, dict):
        return ""
    return verdict_of_report(report) if report.get("requirements") else str(report.get("recommendation") or "")


def proposal_allowed_verdicts(root_dir: Path) -> set:
    """Verdicts that may start a proposal (qualifier settings `verdict.proposal_allowed_on`); NO-GO never does."""
    cfg = load_yaml_safe(Path(root_dir) / "engines" / "qualifier" / "config" / "settings.yaml") or {}
    allowed = (cfg.get("verdict") or {}).get("proposal_allowed_on") or ["GO", "CONDITIONAL GO"]
    return {str(v).strip().upper() for v in allowed} - {"NO-GO"}


def _resolve_callable(dotted_path: str) -> Callable[..., Any]:
    module_name, func_name = dotted_path.split(":", 1)
    mod = importlib.import_module(module_name)
    return getattr(mod, func_name)


class BidPipeline:
    """Controls workspace lifecycle, semantic stage transitions, rollbacks, guards, and module hooks."""

    STAGE_ORDER: List[PipelineStage] = [
        PipelineStage.QUALIFICATION,
        PipelineStage.ANALYSIS,
        PipelineStage.MASTER_PLAN,
        PipelineStage.DRAFTING,
        PipelineStage.FINAL_REVIEW,
        PipelineStage.COMPLETED,
    ]

    HUMAN_GATES = {
        PipelineStage.QUALIFICATION,
        PipelineStage.MASTER_PLAN,
        PipelineStage.FINAL_REVIEW,
    }

    AUTO_ADVANCE_STAGES = {
        PipelineStage.ANALYSIS: PipelineStage.MASTER_PLAN,
        PipelineStage.DRAFTING: PipelineStage.FINAL_REVIEW,
    }

    QUALIFICATION_STUB_MARKER = "Awaiting `rfp-qualifier` agent execution."

    def __init__(
        self,
        root_dir: Path,
        parser_fn: Optional[Callable[[Path], ParsedDocument]] = None,
        exporter_fn: Optional[Callable[[Path, str, str], Dict[str, Any]]] = None,
    ) -> None:
        self.root_dir = root_dir
        self.global_cfg = GlobalConfig.model_validate(_load_yaml(root_dir / "config.yaml"))
        self.core_cfg = CoreConfig.model_validate(_load_yaml(root_dir / "server" / "core" / "config.yaml"))
        self.workspaces_dir = root_dir / self.global_cfg.paths.workspaces_dir
        self._parser_fn = parser_fn
        self._exporter_fn = exporter_fn

    def _run_hooks(self, hook_event: str, payload: Dict[str, Any]) -> None:
        hooks = self.core_cfg.hooks.get(hook_event, [])
        for dotted in hooks:
            fn = _resolve_callable(dotted)
            fn(payload)

    def _get_state_manager(self, rfp_id: str) -> StateManager:
        ws_dir = self.workspaces_dir / rfp_id
        return StateManager(ws_dir)

    def _parse_input(self, file_path: Path) -> ParsedDocument:
        if self._parser_fn is not None:
            return self._parser_fn(file_path)
        from engines.qualifier.core.doc_reader import DocReader

        return DocReader(self.root_dir).parse_single(file_path)

    def _parse_and_write_artifacts(
        self,
        file_paths: List[Path],
        artifacts_dir: Path,
        rfp_id: Optional[str] = None,
        cancel_event: Optional[Any] = None,
        on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> ParsedDocument:
        """Extracts lossless verbatim pages into workspace cache; Doc 2 locks upon Gate 1 qualification approval."""
        from engines.qualifier.core.doc_reader import DocReader

        ws_dir = artifacts_dir.parent
        return DocReader(self.root_dir, parser_fn=self._parser_fn).read_to_workspace_cache(
            file_paths,
            workspace_dir=ws_dir,
            rfp_id=rfp_id,
            cancel_event=cancel_event,
            on_event=on_event,
        )

    def _export_workspace(self, workspace_dir: Path, override_reason: str, actor: str) -> Dict[str, Any]:
        if self._exporter_fn is not None:
            return self._exporter_fn(workspace_dir, override_reason, actor)
        import engines.proposal as proposal

        return proposal.export_proposal(workspace_dir, proposal.load_knowledge(), override_reason=override_reason, actor=actor)

    @staticmethod
    def _initial_stage_runs() -> Dict[str, StageRunRecord]:
        return {
            stage.value: StageRunRecord(status=StageRunStatus.NOT_STARTED)
            for stage in (
                PipelineStage.QUALIFICATION,
                PipelineStage.ANALYSIS,
                PipelineStage.MASTER_PLAN,
                PipelineStage.DRAFTING,
                PipelineStage.FINAL_REVIEW,
            )
        }

    def create_workspace(
        self,
        rfp_id: str,
        input_file: Optional[Path] = None,
        input_files: Optional[List[Path]] = None,
        cancel_event: Optional[Any] = None,
        on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> WorkspaceState:
        clean_id = validate_rfp_slug(rfp_id)
        incoming = [Path(p) for p in (input_files or ([input_file] if input_file is not None else []))]
        if not incoming:
            raise ValueError("At least one incoming RFP document is required.")
        for path in incoming:
            if not path.exists():
                raise FileNotFoundError(f"Incoming RFP document not found: {path}")

        sm = self._get_state_manager(clean_id)
        if sm.state_file.exists():
            raise FileExistsError(f"Workspace '{clean_id}' already exists at {sm.workspace_dir}")

        sm.ensure_dirs()
        now_iso = datetime.now(timezone.utc).isoformat()
        copied_inputs: List[Path] = []
        source_records: List[Dict[str, Any]] = []
        seen_hashes: set[str] = set()

        for src in incoming:
            safe_name = sanitize_filename(src.name)
            dest = sm.input_dir / safe_name
            if dest.exists():
                stem, suffix = Path(safe_name).stem, Path(safe_name).suffix
                dest = sm.input_dir / f"{stem}_{len(copied_inputs) + 1}{suffix}"
            shutil.copy2(src, dest)
            sha = compute_sha256(dest)
            if sha in seen_hashes:
                dest.unlink(missing_ok=True)
                continue
            seen_hashes.add(sha)
            copied_inputs.append(dest)
            source_records.append(
                {
                    "filename": dest.name,
                    "sha256": sha,
                    "size_bytes": dest.stat().st_size,
                    "uploaded_at": now_iso,
                }
            )

        try:
            parsed_doc = self._parse_and_write_artifacts(
                copied_inputs, sm.artifacts_dir, rfp_id=clean_id, cancel_event=cancel_event, on_event=on_event
            )
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Job stopped by user.")
        except Exception:
            # stopped, Groq's daily cap, or a failure: remove the half-made workspace. Pages already read stay in the
            # shared reading cache (keyed by file content), so the next attempt resumes instead of starting over.
            shutil.rmtree(sm.workspace_dir, ignore_errors=True)
            raise

        overview_stub = sm.artifacts_dir / "01_overview_and_gaps.md"
        overview_stub.write_text(
            f"# Project Overview & Traffic-Light Qualification — {clean_id}\n\n"
            "> **What's Inside:** Gate 1 qualification report produced by `rfp-qualifier` — "
            "executive overview, Go/No-Go decision, Traffic-Light Matrix (GREEN/YELLOW/RED), "
            "mitigation options, and Bid Team questions.\n\n"
            f"Status: {self.QUALIFICATION_STUB_MARKER}\n",
            encoding="utf-8",
        )

        primary_name = ", ".join(r["filename"] for r in source_records)
        state = WorkspaceState(
            rfp_id=clean_id,
            source_filename=primary_name,
            source_files=source_records,
            source_sha256=source_records[0]["sha256"] if source_records else None,
            intake_status="READY",
            current_stage=PipelineStage.QUALIFICATION,
            stage_runs=self._initial_stage_runs(),
        )
        sm.snapshot_artifacts(state)
        sm.save(state)
        sm.append_event(
            "WORKSPACE_CREATED",
            {
                "rfp_id": clean_id,
                "source_filename": primary_name,
                "source_files": source_records,
                "initial_stage": PipelineStage.QUALIFICATION.value,
                "warnings": parsed_doc.warnings,
            },
        )

        self._run_hooks("on_ingest", {"rfp_id": clean_id, "workspace": str(sm.workspace_dir)})
        return state

    def append_input_files(self, rfp_id: str, input_files: List[Path]) -> WorkspaceState:
        """Appends supplemental documents to an existing RFP workspace and re-parses the bundle."""
        clean_id = validate_rfp_slug(rfp_id)
        sm = self._get_state_manager(clean_id)
        state = sm.load()
        sm.ensure_dirs()

        existing_hashes = {str(r.get("sha256") or "") for r in state.source_files if r.get("sha256")}
        if state.source_sha256:
            existing_hashes.add(state.source_sha256)

        now_iso = datetime.now(timezone.utc).isoformat()
        added: List[Dict[str, Any]] = []
        for src in input_files:
            if not src.exists():
                raise FileNotFoundError(f"Supplemental document not found: {src}")
            sha = compute_sha256(src)
            if sha in existing_hashes:
                raise FileExistsError(
                    f"Duplicate document detected ('{src.name}' matches already uploaded content in '{clean_id}')."
                )
            safe_name = sanitize_filename(src.name)
            dest = sm.input_dir / safe_name
            if dest.exists():
                stem, suffix = Path(safe_name).stem, Path(safe_name).suffix
                dest = sm.input_dir / f"{stem}_{sha[:8]}{suffix}"
            shutil.copy2(src, dest)
            existing_hashes.add(sha)
            rec = {
                "filename": dest.name,
                "sha256": sha,
                "size_bytes": dest.stat().st_size,
                "uploaded_at": now_iso,
            }
            state.source_files.append(rec)
            added.append(rec)

        all_inputs = sorted(p for p in sm.input_dir.iterdir() if p.is_file())
        self._parse_and_write_artifacts(all_inputs, sm.artifacts_dir, rfp_id=clean_id)
        state.source_filename = ", ".join(p.name for p in all_inputs)
        sm.snapshot_artifacts(state)
        sm.save(state)
        sm.append_event(
            "FILES_APPENDED",
            {"rfp_id": clean_id, "added": added, "total_files": len(all_inputs)},
        )
        return state

    def _validate_advance_preconditions(
        self,
        sm: StateManager,
        stage: PipelineStage,
        force_override: bool,
    ) -> None:
        if stage == PipelineStage.QUALIFICATION:
            if not force_override:
                overview = sm.artifacts_dir / "01_overview_and_gaps.md"
                if not overview.is_file():
                    raise ValueError(
                        "Cannot approve Gate 1 (QUALIFICATION): 01_overview_and_gaps.md is missing. Run stage first."
                    )
                if self.QUALIFICATION_STUB_MARKER in overview.read_text(encoding="utf-8", errors="replace"):
                    raise ValueError(
                        "Cannot approve Gate 1 (QUALIFICATION): 01_overview_and_gaps.md is still awaiting rfp-qualifier execution. "
                        "Run stage first."
                    )
            # Which verdicts may start a proposal: qualifier settings `verdict.proposal_allowed_on` (default GO and
            # CONDITIONAL GO). NO-GO, an eligibility gate clearly not met, always stays at Gate 1. No override.
            verdict = report_verdict(sm.artifacts_dir / "01_qualification.json") or str(sm.load().qualification_decision or "")
            verdict = verdict.strip().upper()
            allowed = proposal_allowed_verdicts(self.root_dir)
            if verdict not in allowed:
                raise ValueError(
                    f"Cannot start the proposal: the qualification verdict is {verdict or 'not available yet'}. "
                    f"Proposals start on {' or '.join(sorted(allowed))}. "
                    + ("A NO-GO means an eligibility requirement about the bidder (registration, experience, turnover, "
                       "certification) is clearly not met." if verdict == "NO-GO"
                       else "Resolve the open eligibility requirements and re-assess.")
                )
            return
        if force_override:
            return
        if stage in (PipelineStage.MASTER_PLAN, PipelineStage.FINAL_REVIEW):
            from engines.proposal import gate_problems

            problems = gate_problems(sm.workspace_dir, stage.value)
            if problems:
                gate = "Gate 2 (plan)" if stage == PipelineStage.MASTER_PLAN else "Gate 3 (final review)"
                raise ValueError(f"Cannot approve {gate}: " + " ".join(problems[:5])
                                 + (f" (+{len(problems) - 5} more)" if len(problems) > 5 else ""))

    def auto_advance_work_stage(
        self,
        rfp_id: str,
        completed_stage: PipelineStage,
        notes: str = "",
    ) -> WorkspaceState:
        """Auto-advances non-gate work stages (ANALYSIS -> MASTER_PLAN, DRAFTING -> FINAL_REVIEW)."""
        next_stage = self.AUTO_ADVANCE_STAGES.get(completed_stage)
        if next_stage is None:
            raise ValueError(f"Stage {completed_stage.value} is a human gate and cannot auto-advance.")

        sm = self._get_state_manager(rfp_id)
        state = sm.load()
        if state.current_stage != completed_stage:
            return state

        edited_files = sm.detect_human_edits(state)
        now = datetime.now(timezone.utc).isoformat()
        state.stage_runs[completed_stage.value] = StageRunRecord(
            status=StageRunStatus.COMPLETED,
            started_at=state.stage_runs.get(completed_stage.value, StageRunRecord()).started_at or now,
            completed_at=now,
            attempts=max(1, state.stage_runs.get(completed_stage.value, StageRunRecord()).attempts),
            artifacts=state.stage_runs.get(completed_stage.value, StageRunRecord()).artifacts,
        )

        entry = GateAuditEntry(
            from_stage=completed_stage,
            to_stage=next_stage,
            action="AUTO_ADVANCE",
            human_edited_files=edited_files,
            notes=notes or f"Work stage {completed_stage.value} completed cleanly; advanced to {next_stage.value}.",
        )
        state.audit_log.append(entry)
        state.current_stage = next_stage
        sm.snapshot_artifacts(state)
        sm.save(state)
        sm.append_event(
            "STAGE_AUTO_ADVANCED",
            {
                "rfp_id": rfp_id,
                "from_stage": completed_stage.value,
                "to_stage": next_stage.value,
            },
        )
        return state

    def advance_gate(
        self,
        rfp_id: str,
        force_override: bool = False,
        human_notes: str = "",
        actor: str = "",
    ) -> WorkspaceState:
        sm = self._get_state_manager(rfp_id)
        state = sm.load()

        if state.current_stage == PipelineStage.COMPLETED:
            return state

        self._validate_advance_preconditions(sm, state.current_stage, force_override=force_override)

        edited_files = sm.detect_human_edits(state)
        current_idx = self.STAGE_ORDER.index(state.current_stage)
        next_stage = self.STAGE_ORDER[current_idx + 1]

        if state.current_stage == PipelineStage.QUALIFICATION:
            self._run_hooks(
                "on_qualify",
                {
                    "rfp_id": rfp_id,
                    "workspace": str(sm.workspace_dir),
                    "edited_files": edited_files,
                    "force_override": force_override,
                },
            )
            if force_override:
                state.risk_acknowledged = True
                state.override_count += 1
                state.qualification_decision = "GO (FORCED OVERRIDE)"
            elif state.qualification_decision == "PENDING":
                state.qualification_decision = "GO"

            # Finalize & lock unaltered Doc 2 (00_parsed_rfp.md Ground Truth + compact 00_parsed_structure.json) for Module 2
            from engines.qualifier.core.doc_reader import DocReader

            DocReader(self.root_dir, parser_fn=self._parser_fn).finalize_ground_truth(
                sm.workspace_dir,
                human_remarks=state.human_remarks,
                evidence_entries=EvidenceVault(sm.workspace_dir).list_evidence(),
            )
        elif state.current_stage == PipelineStage.MASTER_PLAN:
            from engines.proposal import Store, approve_plan

            if Store(sm.workspace_dir).read("plan.json") is not None:
                approve_plan(sm.workspace_dir, actor=actor, force=True)
            self._run_hooks("on_plan", {"rfp_id": rfp_id, "workspace": str(sm.workspace_dir)})

        now = datetime.now(timezone.utc).isoformat()
        existing_run = state.stage_runs.get(state.current_stage.value, StageRunRecord())
        existing_run.status = StageRunStatus.COMPLETED
        existing_run.completed_at = now
        state.stage_runs[state.current_stage.value] = existing_run

        entry = GateAuditEntry(
            from_stage=state.current_stage,
            to_stage=next_stage,
            action="FORCE_OVERRIDE" if force_override else "APPROVE_AND_ADVANCE",
            human_edited_files=edited_files,
            notes=human_notes,
        )
        state.audit_log.append(entry)
        state.current_stage = next_stage
        sm.snapshot_artifacts(state)
        sm.save(state)
        sm.append_event(
            "GATE_ADVANCED",
            {
                "rfp_id": rfp_id,
                "from_stage": entry.from_stage.value,
                "to_stage": entry.to_stage.value,
                "action": entry.action,
                "edited_files": edited_files,
            },
        )
        return state

    def rollback_gate(
        self,
        rfp_id: str,
        target_stage: PipelineStage,
        reason: str = "",
    ) -> WorkspaceState:
        """Rolls workspace back to an earlier stage in STAGE_ORDER."""
        sm = self._get_state_manager(rfp_id)
        state = sm.load()

        current_idx = self.STAGE_ORDER.index(state.current_stage)
        target_idx = self.STAGE_ORDER.index(target_stage)
        if target_idx >= current_idx:
            raise ValueError(
                f"Cannot roll back from {state.current_stage.value} to {target_stage.value}; "
                "target_stage must be strictly earlier."
            )

        edited_files = sm.detect_human_edits(state)
        entry = GateAuditEntry(
            from_stage=state.current_stage,
            to_stage=target_stage,
            action="ROLLBACK",
            human_edited_files=edited_files,
            notes=reason,
        )
        state.audit_log.append(entry)
        state.current_stage = target_stage
        sm.snapshot_artifacts(state)
        sm.save(state)
        sm.append_event(
            "ROLLBACK",
            {
                "rfp_id": rfp_id,
                "from_stage": entry.from_stage.value,
                "to_stage": target_stage.value,
                "reason": reason,
            },
        )
        return state

    def delete_proposal(self, rfp_id: str, actor: str = "") -> WorkspaceState:
        """Deletes the bid's proposal (engines/proposal) and returns the bid to Gate 1, qualified, so a new proposal
        can be started. The RFP, qualification and evidence are kept."""
        import engines.proposal as proposal

        sm = self._get_state_manager(rfp_id)
        state = sm.load()
        if state.current_stage == PipelineStage.QUALIFICATION:
            raise ValueError("This bid has no proposal: it has not passed Gate 1.")
        proposal.delete_proposal(sm.workspace_dir)
        for stage in self.STAGE_ORDER[1:-1]:
            state.stage_runs[stage.value] = StageRunRecord(status=StageRunStatus.NOT_STARTED)
        state.audit_log.append(GateAuditEntry(from_stage=state.current_stage, to_stage=PipelineStage.QUALIFICATION,
                                              action="DELETE_PROPOSAL", notes=f"Proposal deleted by {actor or 'user'}"))
        state.current_stage = PipelineStage.QUALIFICATION
        sm.snapshot_artifacts(state)
        sm.save(state)
        sm.append_event("PROPOSAL_DELETED", {"rfp_id": rfp_id, "actor": actor or None})
        return state

    def get_workspace_artifacts(self, rfp_id: str) -> Dict[str, str]:
        """Returns all current Markdown/JSON artifacts in workspaces/<rfp_id>/artifacts/."""
        sm = self._get_state_manager(rfp_id)
        if not sm.workspace_dir.exists():
            raise FileNotFoundError(f"Workspace not found: {sm.workspace_dir}")
        artifacts: Dict[str, str] = {}
        if sm.artifacts_dir.exists():
            for path in sorted(sm.artifacts_dir.iterdir()):
                if path.is_file():
                    artifacts[path.name] = path.read_text(encoding="utf-8", errors="replace")
        return artifacts

    def submit_requirement_evidence(
        self,
        rfp_id: str,
        req_id: str,
        src_file: Path,
        submitter: str,
        note: str = "",
    ) -> Dict[str, Any]:
        """Stores per-requirement human evidence in EvidenceVault and logs to events.jsonl."""
        from server.core.evidence import EvidenceVault

        sm = self._get_state_manager(rfp_id)
        if not sm.workspace_dir.exists():
            raise FileNotFoundError(f"Workspace not found: {sm.workspace_dir}")

        vault = EvidenceVault(sm.workspace_dir)
        entry = vault.submit_evidence(req_id=req_id, src_file=src_file, submitter=submitter, note=note)
        sm.append_event(
            "EVIDENCE_SUBMITTED",
            {
                "rfp_id": rfp_id,
                "requirement_id": req_id,
                "file_path": entry["file_path"],
                "sha256": entry["sha256"],
                "submitter": submitter,
            },
        )
        return entry

    def export_deliverables(self, rfp_id: str, override_reason: str = "", actor: str = "") -> Dict[str, Any]:
        """Exports the proposal documents (engines/proposal). Blocking check issues stop it unless an override reason is given."""
        sm = self._get_state_manager(rfp_id)
        state = sm.load()
        if state.current_stage in (PipelineStage.QUALIFICATION, PipelineStage.ANALYSIS, PipelineStage.MASTER_PLAN):
            raise ValueError("Cannot export before the proposal sections are written (stage 4).")

        outputs = self._export_workspace(sm.workspace_dir, override_reason, actor)

        sm.snapshot_artifacts(state)
        sm.save(state)
        sm.append_event(
            "EXPORT_DOCX",
            {
                "rfp_id": rfp_id,
                "stage_at_export": state.current_stage.value,
                "actor": actor or None,
                "override_reason": override_reason or None,
                "outputs": outputs,
            },
        )
        self._run_hooks("on_export", {"rfp_id": rfp_id, "outputs": outputs})
        return outputs

    def get_status_summary(self, rfp_id: str) -> Dict[str, Any]:
        sm = self._get_state_manager(rfp_id)
        state = sm.load()
        pending_edits = sm.detect_human_edits(state)
        stage_meta = (
            {
                "id": PipelineStage.COMPLETED.value,
                "step_number": len(PIPELINE_STAGE_CATALOG),
                "label": "Completed (All 5 Stages Approved)",
                "short_label": "Completed",
                "is_gate": False,
                "gate_name": None,
                "auto_advance": False,
                "owner_agent": "proposal-engine",
                "outputs": [],
                "description": "All 5 pipeline stages complete and signed off. Export the proposal documents any time.",
            }
            if state.current_stage == PipelineStage.COMPLETED
            else next(
                (item for item in PIPELINE_STAGE_CATALOG if item["id"] == state.current_stage.value),
                PIPELINE_STAGE_CATALOG[0],
            )
        )
        return {
            "rfp_id": state.rfp_id,
            "source_filename": state.source_filename,
            "current_stage": state.current_stage.value,
            "stage_meta": stage_meta,
            "stage_runs": {k: v.model_dump() for k, v in state.stage_runs.items()},
            "stages": PIPELINE_STAGE_CATALOG,
            "qualification_decision": state.qualification_decision,
            "risk_acknowledged": state.risk_acknowledged,
            "architect_writer_loops": state.architect_writer_loops,
            "uncommitted_human_edits": pending_edits,
            "audit_events": len(state.audit_log),
            "audit_log": [e.model_dump() for e in state.audit_log[-10:]],
        }
