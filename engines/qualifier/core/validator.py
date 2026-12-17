"""Enforces citation grounding on GREEN items and validates Gate 1 transitions."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Dict, List, Set

from server.core.schemas import (
    QualificationReport,
    RequirementPriority,
    TrafficLight,
)
from server.shared.io import load_yaml_safe
from engines.rag import load_company_context_json


def load_qualifier_settings(root_dir: Path | str) -> Dict[str, Any]:
    """Loads `engines/qualifier/config/settings.yaml` cleanly."""
    return load_yaml_safe(Path(root_dir) / "engines" / "qualifier" / "config" / "settings.yaml")


class QualificationValidator:
    """Deterministic guardrails for Gate 1 Qualification Reports."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.cfg: Dict[str, Any] = load_qualifier_settings(self.root_dir)

    def _collect_red_flag_rules(self) -> List[Dict[str, Any]]:
        rules: List[Dict[str, Any]] = []
        manual = self.cfg.get("red_flag_rules", {})
        if manual.get("enabled", True):
            for r in manual.get("rules", []) or []:
                if isinstance(r, dict) and r.get("patterns"):
                    rules.append(r)

        ctx = load_company_context_json(self.root_dir)
        for ex in ctx.get("explicit_exclusions") or []:
            if isinstance(ex, dict) and ex.get("keyword_patterns"):
                rules.append(
                    {
                        "label": ex.get("topic", "Canonical Exclusion"),
                        "patterns": ex["keyword_patterns"],
                        "severity": "RED",
                    }
                )
        comm_rules = (ctx.get("commercial_boundaries") or {}).get("red_flag_rules") or []
        for r in comm_rules:
            if isinstance(r, dict) and r.get("patterns"):
                rules.append(r)
        return rules

    def validate_report(self, report: QualificationReport) -> List[str]:
        """Audits a QualificationReport; downgrades un-cited GREEN items to YELLOW and flags policy exclusions."""
        warnings: List[str] = []
        require_citations = self.cfg.get("override_governance", {}).get("require_citations_for_green", True)
        policy_rules = self._collect_red_flag_rules()

        has_mandatory_red = False
        has_mandatory_yellow = False

        for item in report.requirements:
            req_low = item.requirement_text.lower()
            for rule in policy_rules:
                pats = [str(p).lower().strip() for p in (rule.get("patterns") or []) if str(p).strip()]
                if any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", req_low) for p in pats):
                    label = str(rule.get("label") or "Policy Exclusion")
                    if item.status == TrafficLight.GREEN:
                        item.status = TrafficLight.RED
                        item.gap_reason = (
                            (item.gap_reason or "")
                            + f" [POLICY RED-FLAG: Conflicts with canonical exclusion '{label}'.]"
                        ).strip()
                        warnings.append(f"{item.req_id}: Downgraded GREEN -> RED (matches policy rule '{label}').")
                    elif f"POLICY RED-FLAG" not in (item.gap_reason or ""):
                        item.gap_reason = (
                            (item.gap_reason or "")
                            + f" [POLICY RED-FLAG: Matches '{label}'.]"
                        ).strip()
                    break

            if item.status == TrafficLight.GREEN and require_citations and not item.company_evidence:
                item.status = TrafficLight.YELLOW
                item.gap_reason = (
                    (item.gap_reason or "")
                    + " [AUTO-DOWNGRADED: Marked GREEN without verifiable local citation.]"
                ).strip()
                warnings.append(f"{item.req_id}: Downgraded GREEN -> YELLOW (missing local citation).")

            if item.priority == RequirementPriority.MANDATORY:
                if item.status == TrafficLight.RED:
                    has_mandatory_red = True
                elif item.status == TrafficLight.YELLOW:
                    has_mandatory_yellow = True

        if (has_mandatory_red or has_mandatory_yellow) and not report.risk_acknowledged:
            if report.recommendation.upper() == "GO":
                report.recommendation = "NO-GO"
                warnings.append(
                    "Recommendation forced to NO-GO due to unresolved MANDATORY RED/YELLOW requirements."
                )

        return warnings


def hook_validate_qualification(payload: Dict[str, Any]) -> None:
    """Lifecycle hook invoked by BidPipeline on Gate 1 transition."""
    workspace = Path(payload["workspace"])
    json_report = workspace / "artifacts" / "01_qualification.json"
    if not json_report.exists():
        return
    report = QualificationReport.model_validate_json(json_report.read_text(encoding="utf-8"))
    root_dir = workspace.parent.parent
    validator = QualificationValidator(root_dir=root_dir)
    warnings = validator.validate_report(report)
    if warnings:
        json_report.write_text(report.model_dump_json(indent=2), encoding="utf-8")


def enforce_qualification_invariants(report: QualificationReport) -> List[str]:
    """Enforces strict Gate 1 invariants: non-empty, unique IDs, citations, GREEN evidence, and questions."""
    if not report.requirements:
        raise ValueError("No requirements were extracted.")

    ids = [item.req_id for item in report.requirements]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate requirement IDs detected.")

    summary: List[str] = []
    questions_blob = "\n".join(report.open_questions_for_team)

    for item in report.requirements:
        if not item.rfp_citation.strip():
            raise ValueError(f"Missing RFP citation for {item.req_id}")
        if item.status == TrafficLight.GREEN and not item.company_evidence:
            raise ValueError(f"GREEN requirement {item.req_id} has no local evidence.")
        if (
            item.priority == RequirementPriority.MANDATORY
            and item.status in {TrafficLight.YELLOW, TrafficLight.RED}
            and item.req_id not in questions_blob
        ):
            raise ValueError(f"Human clarification question missing for {item.req_id}")

    summary.append(f"Validated {len(report.requirements)} unique requirement(s).")
    return summary


def verify_requirement_id_coverage(source_ids: Set[str], downstream_ids: Set[str]) -> None:
    """Ensures no requirement IDs from Gate 1 are silently dropped downstream."""
    missing = sorted(source_ids - downstream_ids)
    if missing:
        raise ValueError(f"Downstream artifact is missing requirement ID(s): {missing}")
