"""Markdown Deliverable Renderer (`engines/qualifier/core/renderer.py`).

Generates ONE clean, executive-ready Gate 1 human deliverable (`01_overview_and_gaps.md`)
from a validated `QualificationReport`, following the Executive Overview & Strategy sample layout:
  1. Executive Summary (`Project:` overview + `Item | Details` Opportunity Snapshot table)
  2. Evaluation Criteria & Submission Strategy (`Criteria | Marks | Requirement | Fit Status | What to Attach / Recommendation`)
  3. Requirements Compliance & Gap Analysis (Traffic-Light counts, Mandatory/Desirable compliance & gaps with `[Page N]` & `[source: ...]`)
  4. Best Relevant Experiences to Submit (`Priority | Project Type | Matched Company Reference | Attachments Required`)
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from server.core.schemas import (
    QualificationReport,
    RequirementPriority,
    TrafficLight,
)


def md_cell(value: Any, max_len: int = 0) -> str:
    """Formats arbitrary text safely inside a single Markdown table cell without truncating key context."""
    text = re.sub(r"\s+", " ", str(value or "")).strip().replace("|", "\\|")
    if max_len > 0 and len(text) > max_len:
        return text[: max_len - 3].rstrip() + "..."
    return text or "—"


def _format_scope_markdown(raw: str) -> str:
    """Normalizes cramped bold subheadings into spaced H3 blocks with blank lines before bullets."""
    if not raw or not raw.strip():
        return ""
    out_lines: List[str] = []
    for line in raw.replace("\r\n", "\n").splitlines():
        s = line.strip()
        m_bold_hdr = re.match(r"^\*\*([^*]{3,80})\*\*[:\s]*$", s)
        if m_bold_hdr:
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            out_lines.append(f"### {m_bold_hdr.group(1).strip()}")
            out_lines.append("")
            continue
        if (s.startswith("- ") or s.startswith("* ")) and out_lines and out_lines[-1] and not out_lines[-1].lstrip().startswith(("-", "*")):
            out_lines.append("")
        out_lines.append(line.rstrip())
    return "\n".join(out_lines).strip()


def format_display_req_id(raw_id: str, index: int) -> str:
    """Formats ugly block-hash requirement IDs into readable short tags while preserving clean REQ-M01 IDs."""
    clean = (raw_id or "").strip()
    if re.match(r"^(REQ|MAND|DES|CRIT)-?[A-Z0-9]+$", clean, re.IGNORECASE) and len(clean) <= 18:
        return clean.upper()
    return f"REQ-{index + 1:02d}"


def render_overview_and_gaps_md(report: QualificationReport, warnings: List[str], *, company_name: str = "") -> str:
    """Renders the unified `01_overview_and_gaps.md` deliverable from a validated QualificationReport."""
    facts = report.key_facts_and_figures or {}
    snap = facts.get("opportunity_snapshot") or {}
    eval_rows = facts.get("evaluation_criteria") or []
    best_exp = facts.get("best_experiences") or []

    mand = [r for r in report.requirements if r.priority == RequirementPriority.MANDATORY]
    des = [r for r in report.requirements if r.priority == RequirementPriority.DESIRABLE]
    g_cnt = sum(1 for r in report.requirements if r.status == TrafficLight.GREEN)
    y_cnt = sum(1 for r in report.requirements if r.status == TrafficLight.YELLOW)
    r_cnt = sum(1 for r in report.requirements if r.status == TrafficLight.RED)

    req_id_display_map: Dict[str, str] = {}
    for idx, r in enumerate(mand):
        req_id_display_map[r.req_id] = format_display_req_id(r.req_id, idx)
    for idx, r in enumerate(des):
        req_id_display_map[r.req_id] = format_display_req_id(r.req_id, len(mand) + idx)

    def _clean_req_refs(text: str) -> str:
        out = str(text or "")
        for raw_id, short_id in req_id_display_map.items():
            if raw_id != short_id and raw_id in out:
                out = out.replace(raw_id, short_id)
        return out

    lines: List[str] = [
        f"# Executive Overview, Go / No-Go & Gaps — {report.project_title}",
        "",
        f"> Recommendation: {report.recommendation}",
        "",
    ]
    disc_meta = facts.get("discovery_metadata") or {}
    funnel_parts: List[str] = []
    if disc_meta.get("l1_status"):
        l1_raw = str(disc_meta.get("l1_status"))
        l1_disp = "In-Domain" if "IN_DOMAIN" in l1_raw else ("Manual Review" if "MANUAL" in l1_raw else l1_raw)
        funnel_parts.append(f"**Domain Match:** `{l1_disp}`")
    funnel_parts.append(
        f"**Compliance Audit:** `{g_cnt}/{len(report.requirements)} Compliant`"
        + (f" (`{r_cnt} Red`)" if r_cnt else "")
    )
    lines.extend([" | ".join(funnel_parts), ""])

    if facts.get("historical_archive_warning"):
        lines.extend([f"> **Archive / Solicitation Notice:** {facts['historical_archive_warning']}", ""])

    recheck_changes = (facts.get("knowledge_recheck") or {}).get("changed") or []
    if recheck_changes:
        moves = ", ".join(f"{c['req_id']} {c['before']} → {c['after']}" for c in recheck_changes)
        lines.extend([
            f"> **Company knowledge updated ({facts['knowledge_recheck'].get('at', '')}):** re-checked against the new data: {moves}. "
            "The recommendation below was written before this change; re-run Gate 1 to refresh it.",
            "",
        ])

    if facts.get("verdict_rationale"):
        lines.extend([f"**Decision Rationale:** {facts['verdict_rationale']}", ""])

    def _clean_snap(raw_val: Any) -> str:
        return re.sub(r"\s*\[source:\s*[^\]]+\]", "", str(raw_val or "")).strip()

    lines.extend(["", "---", "", "## 1. Executive Summary", "", report.executive_summary, ""])

    scope_summary = _format_scope_markdown(str(facts.get("scope_and_commercial_summary") or ""))
    if scope_summary:
        lines.extend(["---", "", "## 2. Scope, Technical & Commercial Highlights", "", scope_summary, ""])

    lines.extend([
        "---",
        "",
        "## 3. Opportunity Snapshot",
        "",
        "| Item | Details |",
        "| :--- | :--- |",
    ])
    snapshot_fields = [
        ("Procuring Agency", _clean_snap(snap.get("procuring_agency")) or report.client_name),
        ("Tender No.", _clean_snap(snap.get("tender_no")) or _clean_snap(disc_meta.get("tender_no")) or report.rfp_id),
        ("Submission Method", _clean_snap(snap.get("submission_method")) or "Not specified in document"),
        ("Submission Deadline", _clean_snap(snap.get("submission_deadline")) or report.submission_deadline or "Not specified in document"),
        ("Bid Opening", _clean_snap(snap.get("bid_opening")) or "Not specified in document"),
        ("Bid Security", _clean_snap(snap.get("bid_security")) or "Not specified in document"),
        ("Evaluation Method", _clean_snap(snap.get("evaluation_method")) or "Technical + Financial"),
        ("Technical Passing Score", _clean_snap(snap.get("passing_score")) or "Not specified in document"),
        ("Performance Guarantee", _clean_snap(snap.get("performance_guarantee")) or "Not specified in document"),
    ]
    for k, v in snapshot_fields:
        lines.append(f"| **{md_cell(k)}** | {md_cell(v, 300)} |")
    lines.append("")

    # 4. Evaluation Criteria & Submission Strategy
    lines.extend([
        "",
        "---",
        "",
        "## 4. Evaluation Criteria & Submission Strategy",
        "",
        "| Criteria | Marks | Requirement | Fit Status | What to Attach / Recommendation |",
        "| :--- | :---: | :--- | :---: | :--- |",
    ])
    if eval_rows:
        for row in eval_rows:
            cite_suffix = f" ({md_cell(row.get('rfp_citation'))})" if row.get("rfp_citation") else ""
            fit = str(row.get("fit_status") or "YELLOW").strip().upper()
            lines.append(
                f"| {md_cell(row.get('criteria'))} | {md_cell(row.get('marks'))} | "
                f"{md_cell(row.get('requirement'))}{cite_suffix} | "
                f"**{md_cell(fit)}** | {md_cell(row.get('action_needed'))} |"
            )
    else:
        for idx, req in enumerate(mand[:12]):
            disp_id = format_display_req_id(req.req_id, idx)
            cite = req.company_evidence[0].format_tag() if req.company_evidence else (req.gap_reason or "Verify & attach proof")
            lines.append(
                f"| {md_cell(req.category)} ({disp_id}) | Mandatory | "
                f"{md_cell(req.requirement_text)} ({md_cell(req.rfp_citation)}) | "
                f"**{req.status.value}** | {md_cell(req.recommended_action or cite)} |"
            )
    lines.extend(["", "---", ""])

    # 5. Requirements Compliance & Gap Analysis (Unified Traffic-Light + Citations + Gaps)
    lines.extend([
        "## 5. Requirements Compliance & Gap Analysis",
        "",
        f"- **Total Evaluated Requirements:** `{len(report.requirements)}` (`{len(mand)}` Mandatory | `{len(des)}` Desirable)",
        f"- **Traffic-Light Breakdown:** **GREEN** `{g_cnt}` | **YELLOW** `{y_cnt}` | **RED** `{r_cnt}`",
        "",
        "### Mandatory Requirements & Gaps (`MUST` / `SHALL` / Eligibility)",
        "",
        "| Req ID | Category | Citation | Status | Requirement Summary | Local Proof `[source: ...]` or Gap | Action Needed |",
        "| :--- | :--- | :--- | :---: | :--- | :--- | :--- |",
    ])
    if mand:
        for idx, r in enumerate(mand):
            disp_id = format_display_req_id(r.req_id, idx)
            proof_or_gap = (
                "; ".join(ev.format_tag() for ev in r.company_evidence)
                if (r.status == TrafficLight.GREEN and r.company_evidence)
                else (r.gap_reason or "Evidence pending verification")
            )
            action = r.recommended_action or ("Include verified evidence pack" if r.status == TrafficLight.GREEN else "Provide proof or mark risk override")
            lines.append(
                f"| {md_cell(disp_id, 30)} | {md_cell(r.category, 60)} | {md_cell(r.rfp_citation, 60)} | "
                f"**{r.status.value}** | {md_cell(r.requirement_text)} | {md_cell(proof_or_gap)} | {md_cell(action)} |"
            )
    else:
        lines.append("| — | General | — | **YELLOW** | No standalone mandatory clauses isolated. | Review full solicitation body | Manual confirmation |")
    lines.append("")

    if des:
        lines.extend([
            "### Desirable & Value-Add Requirements (`SHOULD` / `PREFERRED`)",
            "",
            "| Req ID | Category | Citation | Status | Requirement Summary | Evidence / Competitive Note |",
            "| :--- | :--- | :--- | :---: | :--- | :--- |",
        ])
        for idx, r in enumerate(des):
            disp_id = format_display_req_id(r.req_id, len(mand) + idx)
            proof = (
                "; ".join(ev.format_tag() for ev in r.company_evidence)
                if (r.status == TrafficLight.GREEN and r.company_evidence)
                else (r.gap_reason or "Advisory / value-add")
            )
            lines.append(
                f"| {md_cell(disp_id, 30)} | {md_cell(r.category, 60)} | {md_cell(r.rfp_citation, 60)} | "
                f"**{r.status.value}** | {md_cell(r.requirement_text)} | {md_cell(proof)} |"
            )
        lines.append("")

    gap_items = [g for g in (facts.get("critical_gaps_and_remediation") or []) if isinstance(g, dict)]
    if gap_items:
        lines.extend([
            "### Critical Gaps & Pre-Submission Remediation Plan",
            "",
            "| Gap / Risk | Severity | Impacted Reqs | Business / Compliance Impact | Actionable Remediation Step |",
            "| :--- | :---: | :--- | :--- | :--- |",
        ])
        for g in gap_items:
            reqs_ref = ", ".join(str(x) for x in (g.get("affected_req_ids") or [])[:5]) or "—"
            lines.append(
                f"| **{md_cell(g.get('gap_title'))}** | **{md_cell(g.get('severity') or 'MEDIUM', 16)}** | "
                f"{md_cell(_clean_req_refs(reqs_ref), 60)} | {md_cell(g.get('impact'))} | {md_cell(g.get('remediation_step'))} |"
            )
        lines.append("")

    # 6. Best Relevant Experiences to Submit
    lines.extend([
        "---",
        "",
        "## 6. Best Relevant Experiences to Submit",
        "",
        "For maximum scoring, submit up to **5 projects** matching these priority categories:",
        "",
        "| Priority | Project Type | Matched Company Reference | Attachments Required |",
        "| :---: | :--- | :--- | :--- |",
    ])
    if best_exp:
        for exp in best_exp[:8]:
            lines.append(
                f"| {md_cell(exp.get('priority') or '—')} | {md_cell(exp.get('project_type'))} | "
                f"{md_cell(exp.get('matched_project'))} (`{md_cell(exp.get('source_file'))}`) | "
                f"{md_cell(exp.get('attachments_required'))} |"
            )
    else:
        org_label = company_name or "indexed company portfolio"
        lines.append(
            f"| 1 | Relevant Technical / IT Implementation | Match from {org_label} (**YELLOW**) | "
            "Contract + Completion Certificate + Client Reference |"
        )
    lines.append("")

    return "\n".join(lines)
