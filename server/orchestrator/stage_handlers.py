"""Modular per-stage execution handlers for OrchestratorRunner."""

from __future__ import annotations

import json
import time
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
    kb_hint: str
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


def _run_analysis(runner: OrchestratorRunner, ctx: StageExecutionContext) -> List[str]:
    runner._require_artifacts(
        ctx.artifacts_abs, ["00_parsed_rfp.md", "01_overview_and_gaps.md"], PipelineStage.ANALYSIS
    )
    parsed_abs = ctx.artifacts_abs / "00_parsed_rfp.md"
    overview_abs = ctx.artifacts_abs / "01_overview_and_gaps.md"
    biz_abs = ctx.artifacts_abs / "02a_business_analysis.md"
    tech_abs = ctx.artifacts_abs / "02b_technical_analysis.md"

    if ctx.use_openclaw:
        biz_prompt = (
            f"You are running Stage 2 Business Analysis for RFP '{ctx.rfp_id}'.\n"
            "ALWAYS use these exact ABSOLUTE paths:\n"
            f"- Read: {overview_abs}\n"
            f"- Read: {parsed_abs}\n"
            f"- Query knowledge base via: {ctx.kb_hint}\n"
            f"- Write output Markdown to: {biz_abs}\n\n"
            "Follow your SKILL.md to produce the complete business & commercial analysis. "
            "Write to the exact output path AND include the full Markdown in your final response."
        )
        tech_prompt = (
            f"You are running Stage 2 Technical Analysis for RFP '{ctx.rfp_id}'.\n"
            "ALWAYS use these exact ABSOLUTE paths:\n"
            f"- Read: {overview_abs}\n"
            f"- Read: {parsed_abs}\n"
            f"- Query knowledge base via: {ctx.kb_hint}\n"
            f"- Write output Markdown to: {tech_abs}\n\n"
            "Follow your SKILL.md to produce the complete technical architecture & delivery analysis. "
            "Write to the exact output path AND include the full Markdown in your final response."
        )
        biz_stdout, tech_stdout = runner._run_dual_tasks(
            use_openclaw=True,
            allow_parallel=runner.parallel_stage2,
            fn_a=lambda: runner._invoke_openclaw_agent(runner.agent_ids["business_analyst"], biz_prompt),
            fn_b=lambda: runner._invoke_openclaw_agent(runner.agent_ids["technical_analyst"], tech_prompt),
        )
    else:
        parsed_text = parsed_abs.read_text(encoding="utf-8", errors="replace")
        overview_text = overview_abs.read_text(encoding="utf-8", errors="replace")
        biz_sys = runner._load_agent_system_prompt("business_analyst")
        tech_sys = runner._load_agent_system_prompt("technical_analyst")
        rfp_digest = runner._prepare_rfp_context(
            parsed_text,
            focus="Stage 2 Analysis: commercial terms, SLAs, staffing, pricing, compliance, technical architecture, security, integration",
            system_prompt=biz_sys,
            usage_acc=ctx.usage_acc,
        )
        biz_kb = runner._gather_kb_context("company credentials case studies commercial governance SLA staffing", top_k=6)
        tech_kb = runner._gather_kb_context("technical architecture cloud security deployment observability integration", top_k=6)

        biz_prompt = (
            f"Produce `02a_business_analysis.md` for RFP '{ctx.rfp_id}'. Include Commercial Structure, Value Proposition, "
            "Applicable Case Studies (`[source: ...]`), SLA/Governance Risk Matrix, Effort & Staffing Model, and Missing Commercial Inputs.\n\n"
            f"### Gate 1 Qualification Overview\n{overview_text[:6000]}\n\n"
            f"### Company Knowledge Base Excerpts\n{biz_kb}\n\n"
            f"### RFP Findings\n{rfp_digest}"
        )
        tech_prompt = (
            f"Produce `02b_technical_analysis.md` for RFP '{ctx.rfp_id}'. Include Solution Architecture, Stack Justification, "
            "Security & Compliance Controls (`[source: ...]`), Integration & Data Flow, Delivery Phasing, and Technical Risk/Placeholder register.\n\n"
            f"### Gate 1 Qualification Overview\n{overview_text[:6000]}\n\n"
            f"### Company Knowledge Base Excerpts\n{tech_kb}\n\n"
            f"### RFP Findings\n{rfp_digest}"
        )
        biz_stdout, tech_stdout = runner._run_dual_tasks(
            use_openclaw=False,
            allow_parallel=runner.parallel_stage2,
            fn_a=lambda: runner._call_groq_turn(biz_sys, biz_prompt, ctx.usage_acc, reasoning_effort="medium"),
            fn_b=lambda: runner._call_groq_turn(tech_sys, tech_prompt, ctx.usage_acc, reasoning_effort="medium"),
        )

    runner._ensure_artifact_written(biz_abs, biz_stdout, runner.agent_ids["business_analyst"])
    runner._ensure_artifact_written(tech_abs, tech_stdout, runner.agent_ids["technical_analyst"])
    return [biz_abs.name, tech_abs.name]


def _run_master_plan(runner: OrchestratorRunner, ctx: StageExecutionContext) -> List[str]:
    runner._require_artifacts(
        ctx.artifacts_abs,
        ["01_overview_and_gaps.md", "02a_business_analysis.md", "02b_technical_analysis.md"],
        PipelineStage.MASTER_PLAN,
    )
    overview_abs = ctx.artifacts_abs / "01_overview_and_gaps.md"
    biz_abs = ctx.artifacts_abs / "02a_business_analysis.md"
    tech_abs = ctx.artifacts_abs / "02b_technical_analysis.md"
    plan_abs = ctx.artifacts_abs / "03_master_plan.md"

    if ctx.use_openclaw:
        arch_prompt = (
            f"You are running Mode A (Stage 3 Master Plan / Gate 2) for RFP '{ctx.rfp_id}'.\n"
            "ALWAYS use these exact ABSOLUTE paths:\n"
            f"- Read: {overview_abs}\n"
            f"- Read: {biz_abs}\n"
            f"- Read: {tech_abs}\n"
            f"- Write output Markdown to: {plan_abs}\n\n"
            "Reconcile timeline, staffing, and SLA assumptions into a unified Master Plan for both "
            "Business_Proposal and Technical_Proposal. Surface all consolidated human decisions at the top. "
            "Write to the exact output path AND include the full Markdown in your final response."
        )
        arch_stdout = runner._invoke_openclaw_agent(runner.agent_ids["bid_architect"], arch_prompt)
    else:
        arch_sys = runner._load_agent_system_prompt("bid_architect")
        overview_text = overview_abs.read_text(encoding="utf-8", errors="replace")
        biz_text = biz_abs.read_text(encoding="utf-8", errors="replace")
        tech_text = tech_abs.read_text(encoding="utf-8", errors="replace")
        arch_prompt = (
            f"Run Mode A (Stage 3 Unified Master Plan / Gate 2) for RFP '{ctx.rfp_id}'.\n"
            "Reconcile timeline, staffing, commercial SLA assumptions, and cross-proposal consistency into `03_master_plan.md`.\n"
            "Surface consolidated Human Decisions Required at the top before outlining section-by-section blueprints for both Business_Proposal and Technical_Proposal.\n\n"
            f"### Gate 1 Qualification Overview\n{overview_text[:5000]}\n\n"
            f"### Business Analysis (02a)\n{biz_text[:8000]}\n\n"
            f"### Technical Analysis (02b)\n{tech_text[:8000]}"
        )
        arch_stdout = runner._call_groq_turn(arch_sys, arch_prompt, ctx.usage_acc, reasoning_effort="high")

    runner._ensure_artifact_written(plan_abs, arch_stdout, runner.agent_ids["bid_architect"])
    return [plan_abs.name]


def _run_drafting(runner: OrchestratorRunner, ctx: StageExecutionContext) -> List[str]:
    runner._require_artifacts(
        ctx.artifacts_abs,
        ["03_master_plan.md", "02a_business_analysis.md", "02b_technical_analysis.md"],
        PipelineStage.DRAFTING,
    )
    plan_abs = ctx.artifacts_abs / "03_master_plan.md"
    biz_analysis_abs = ctx.artifacts_abs / "02a_business_analysis.md"
    tech_analysis_abs = ctx.artifacts_abs / "02b_technical_analysis.md"
    biz_draft_abs = ctx.artifacts_abs / "04_business_draft.md"
    tech_draft_abs = ctx.artifacts_abs / "04_technical_draft.md"
    audit_abs = ctx.artifacts_abs / "04_audit_notes.md"
    parsed_abs = ctx.artifacts_abs / "00_parsed_rfp.md"

    plan_text = biz_analysis_text = tech_analysis_text = writer_sys = arch_sys = biz_kb = tech_kb = rfp_audit_digest = ""
    if not ctx.use_openclaw:
        plan_text = plan_abs.read_text(encoding="utf-8", errors="replace")
        biz_analysis_text = biz_analysis_abs.read_text(encoding="utf-8", errors="replace")
        tech_analysis_text = tech_analysis_abs.read_text(encoding="utf-8", errors="replace")
        parsed_text = parsed_abs.read_text(encoding="utf-8", errors="replace") if parsed_abs.is_file() else ""
        writer_sys = runner._load_agent_system_prompt("proposal_writer")
        arch_sys = runner._load_agent_system_prompt("bid_architect")
        biz_kb = runner._gather_kb_context("executive summary company profile case studies SLA compliance", top_k=6, consumer_profile="public_proposal")
        tech_kb = runner._gather_kb_context("technical architecture security ISO compliance delivery roadmap", top_k=6, consumer_profile="public_proposal")
        rfp_audit_digest = (
            runner._prepare_rfp_context(
                parsed_text,
                focus="Mandatory requirements & compliance checklist for draft audit",
                system_prompt=arch_sys,
                usage_acc=ctx.usage_acc,
            )
            if parsed_text
            else "(Parsed RFP missing)"
        )

    for loop_idx in range(1, runner.max_loops + 1):
        if ctx.use_openclaw:
            revision_note = "" if loop_idx == 1 else f"\n- Fix all findings listed in prior audit report: {audit_abs}"
            biz_draft_prompt = (
                f"You are running Stage 4 Business Proposal Drafting (pass {loop_idx}/{runner.max_loops}) for RFP '{ctx.rfp_id}'.\n"
                "ALWAYS use these exact ABSOLUTE paths:\n"
                f"- Read Master Plan: {plan_abs}\n"
                f"- Read Business Analysis: {biz_analysis_abs}{revision_note}\n"
                f"- Query knowledge base via: {ctx.kb_hint}\n"
                f"- Write Business Proposal Markdown to: {biz_draft_abs}\n\n"
                "Draft the complete Business Proposal (Executive Summary, Company Qualifications, "
                "Relevant Case Studies, Delivery Governance, Commercial & SLA Alignment, Compliance Matrix) "
                "using [source: ...] citations or [PLACEHOLDER: ...] tags. "
                "Write to the exact output path AND include the full Markdown in your final response."
            )
            tech_draft_prompt = (
                f"You are running Stage 4 Technical Proposal Drafting (pass {loop_idx}/{runner.max_loops}) for RFP '{ctx.rfp_id}'.\n"
                "ALWAYS use these exact ABSOLUTE paths:\n"
                f"- Read Master Plan: {plan_abs}\n"
                f"- Read Technical Analysis: {tech_analysis_abs}{revision_note}\n"
                f"- Query knowledge base via: {ctx.kb_hint}\n"
                f"- Write Technical Proposal Markdown to: {tech_draft_abs}\n\n"
                "Draft the complete Technical Proposal (Technical Understanding, Solution Architecture, "
                "Security & Compliance Controls, Implementation Roadmap, Team & Resource Plan, Risk Mitigation) "
                "using [source: ...] citations or [PLACEHOLDER: ...] tags. "
                "Write to the exact output path AND include the full Markdown in your final response."
            )
            biz_stdout, tech_stdout = runner._run_dual_tasks(
                use_openclaw=True,
                allow_parallel=runner.parallel_stage3,
                fn_a=lambda: runner._invoke_openclaw_agent(runner.agent_ids["proposal_writer"], biz_draft_prompt),
                fn_b=lambda: runner._invoke_openclaw_agent(runner.agent_ids["proposal_writer"], tech_draft_prompt),
            )
        else:
            prior_audit = audit_abs.read_text(encoding="utf-8", errors="replace") if loop_idx > 1 and audit_abs.is_file() else ""
            rev_block = f"\n\n### Prior Audit Findings to Fix\n{prior_audit[:3500]}" if prior_audit else ""
            biz_prompt = (
                f"Draft Stage 4 Business Proposal (`04_business_draft.md`, pass {loop_idx}/{runner.max_loops}) for RFP '{ctx.rfp_id}'.\n"
                "Include: Executive Summary, Company Qualifications, Relevant Case Studies, Delivery Governance, "
                "Commercial & SLA Alignment, Compliance Matrix. Use `[source: ...]` citations or `[PLACEHOLDER: ...]` tags.\n\n"
                f"### Master Plan\n{plan_text[:6500]}\n\n"
                f"### Business Analysis\n{biz_analysis_text[:7000]}\n\n"
                f"### Company Knowledge Base Excerpts\n{biz_kb}{rev_block}"
            )
            tech_prompt = (
                f"Draft Stage 4 Technical Proposal (`04_technical_draft.md`, pass {loop_idx}/{runner.max_loops}) for RFP '{ctx.rfp_id}'.\n"
                "Include: Technical Understanding, Solution Architecture, Security & Compliance Controls, "
                "Implementation Roadmap, Team & Resource Plan, Risk Mitigation. Use `[source: ...]` citations or `[PLACEHOLDER: ...]` tags.\n\n"
                f"### Master Plan\n{plan_text[:6500]}\n\n"
                f"### Technical Analysis\n{tech_analysis_text[:7000]}\n\n"
                f"### Company Knowledge Base Excerpts\n{tech_kb}{rev_block}"
            )
            biz_stdout, tech_stdout = runner._run_dual_tasks(
                use_openclaw=False,
                allow_parallel=runner.parallel_stage3,
                fn_a=lambda: runner._call_groq_turn(writer_sys, biz_prompt, ctx.usage_acc, reasoning_effort="medium"),
                fn_b=lambda: runner._call_groq_turn(writer_sys, tech_prompt, ctx.usage_acc, reasoning_effort="medium"),
            )

        runner._ensure_artifact_written(biz_draft_abs, biz_stdout, runner.agent_ids["proposal_writer"])
        runner._ensure_artifact_written(tech_draft_abs, tech_stdout, runner.agent_ids["proposal_writer"])

        if ctx.use_openclaw:
            audit_prompt = (
                f"You are running Mode B (Writer Draft Audit loop {loop_idx}/{runner.max_loops}) for RFP '{ctx.rfp_id}'.\n"
                "ALWAYS use these exact ABSOLUTE paths:\n"
                f"- Read RFP: {parsed_abs}\n"
                f"- Read Master Plan: {plan_abs}\n"
                f"- Read Business Draft: {biz_draft_abs}\n"
                f"- Read Technical Draft: {tech_draft_abs}\n"
                f"- Write Audit Notes to: {audit_abs}\n\n"
                "Check every mandatory requirement against both drafts, flag uncited claims or missing [PLACEHOLDER] tags. "
                "Start your audit with `AUDIT_VERDICT: PASS` or `AUDIT_VERDICT: FAIL`. "
                "Write your audit summary to the exact output path AND include it in your final response."
            )
            audit_stdout = runner._invoke_openclaw_agent(runner.agent_ids["bid_architect"], audit_prompt)
        else:
            if runner.inter_chunk_delay_seconds > 0:
                time.sleep(runner.inter_chunk_delay_seconds)
            biz_draft_txt = biz_draft_abs.read_text(encoding="utf-8", errors="replace")
            tech_draft_txt = tech_draft_abs.read_text(encoding="utf-8", errors="replace")
            audit_prompt = (
                f"Run Mode B (Writer Draft Audit loop {loop_idx}/{runner.max_loops}) for RFP '{ctx.rfp_id}'.\n"
                "Verify every mandatory RFP requirement against both drafts, flag uncited claims or missing `[PLACEHOLDER]` tags.\n"
                "Start the very first line with `AUDIT_VERDICT: PASS` or `AUDIT_VERDICT: FAIL`.\n\n"
                f"### RFP Mandatory Requirements / Findings\n{rfp_audit_digest[:5500]}\n\n"
                f"### Master Plan\n{plan_text[:3500]}\n\n"
                f"### Business Draft\n{biz_draft_txt[:6000]}\n\n"
                f"### Technical Draft\n{tech_draft_txt[:6000]}"
            )
            audit_stdout = runner._call_groq_turn(
                arch_sys, audit_prompt, ctx.usage_acc, reasoning_effort="high", max_tokens=2048
            )

        runner._ensure_artifact_written(audit_abs, audit_stdout, runner.agent_ids["bid_architect"])
        ctx.state.architect_writer_loops = loop_idx
        if not runner._audit_failed(audit_abs.read_text(encoding="utf-8", errors="replace")):
            break

    return [biz_draft_abs.name, tech_draft_abs.name, audit_abs.name]


def _run_final_review(runner: OrchestratorRunner, ctx: StageExecutionContext) -> List[str]:
    runner._require_artifacts(
        ctx.artifacts_abs, ["04_business_draft.md", "04_technical_draft.md"], PipelineStage.FINAL_REVIEW
    )
    edited = ctx.sm.detect_human_edits(ctx.state)
    delta_abs = ctx.artifacts_abs / "05_human_delta_audit.md"
    delta_summary = (
        f"# Stage 5 Final Review & Human-Edit Delta Audit — {ctx.rfp_id}\n\n"
        f"Modified files detected: {', '.join(edited) if edited else 'None'}\n"
    )
    delta_abs.write_text(delta_summary, encoding="utf-8")

    if edited:
        biz_draft_abs = ctx.artifacts_abs / "04_business_draft.md"
        tech_draft_abs = ctx.artifacts_abs / "04_technical_draft.md"
        parsed_abs = ctx.artifacts_abs / "00_parsed_rfp.md"
        if ctx.use_openclaw:
            prompt = (
                f"You are running Mode C (Stage 5 Read-Only Post-Human Edit Delta Check) for RFP '{ctx.rfp_id}'.\n"
                "ALWAYS use these exact ABSOLUTE paths:\n"
                f"- Read RFP: {parsed_abs}\n"
                f"- Read Business Draft: {biz_draft_abs}\n"
                f"- Read Technical Draft: {tech_draft_abs}\n"
                f"- Append compliance findings to: {delta_abs}\n\n"
                "Do NOT rewrite human prose. Report only if a mandatory requirement was accidentally deleted or contradicted."
            )
            stdout = runner._invoke_openclaw_agent(runner.agent_ids["bid_architect"], prompt)
        else:
            arch_sys = runner._load_agent_system_prompt("bid_architect")
            parsed_txt = parsed_abs.read_text(encoding="utf-8", errors="replace") if parsed_abs.is_file() else ""
            rfp_digest = runner._prepare_rfp_context(
                parsed_txt,
                focus="Mandatory requirements check against human-edited proposal drafts",
                system_prompt=arch_sys,
                usage_acc=ctx.usage_acc,
            )
            biz_txt = biz_draft_abs.read_text(encoding="utf-8", errors="replace")
            tech_txt = tech_draft_abs.read_text(encoding="utf-8", errors="replace")
            prompt = (
                f"Run Mode C (Stage 5 Read-Only Post-Human Edit Delta Check) for RFP '{ctx.rfp_id}'.\n"
                f"Edited files: {', '.join(edited)}.\n"
                "Do NOT rewrite human prose. Report only if any mandatory requirement was deleted, weakened, or contradicted.\n\n"
                f"### RFP Mandatory Findings\n{rfp_digest[:5500]}\n\n"
                f"### Business Draft\n{biz_txt[:6500]}\n\n"
                f"### Technical Draft\n{tech_txt[:6500]}"
            )
            stdout = runner._call_groq_turn(arch_sys, prompt, ctx.usage_acc, reasoning_effort="medium", max_tokens=2048)

        if stdout:
            delta_abs.write_text(delta_summary + "\n" + stdout + "\n", encoding="utf-8")

    return [delta_abs.name]


STAGE_HANDLERS: Dict[PipelineStage, Callable[[OrchestratorRunner, StageExecutionContext], List[str]]] = {
    PipelineStage.QUALIFICATION: _run_qualification,
    PipelineStage.ANALYSIS: _run_analysis,
    PipelineStage.MASTER_PLAN: _run_master_plan,
    PipelineStage.DRAFTING: _run_drafting,
    PipelineStage.FINAL_REVIEW: _run_final_review,
}
