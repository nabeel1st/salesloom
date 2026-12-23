"""Enforces citation grounding on GREEN items and validates Gate 1 transitions."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set

from engines.knowledge import Knowledge, current_knowledge
from server.core.schemas import (
    QualificationReport,
    RequirementPriority,
    TrafficLight,
)
from server.shared.io import load_yaml_safe


def load_qualifier_settings(root_dir: Path | str) -> Dict[str, Any]:
    """Loads `engines/qualifier/config/settings.yaml` cleanly."""
    return load_yaml_safe(Path(root_dir) / "engines" / "qualifier" / "config" / "settings.yaml")


class QualificationValidator:
    """Deterministic guardrails for Gate 1 Qualification Reports."""

    def __init__(self, root_dir: Path, *, knowledge: Optional[Knowledge] = None) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.cfg: Dict[str, Any] = load_qualifier_settings(self.root_dir)
        self._knowledge = knowledge

    def validate_report(self, report: QualificationReport) -> List[str]:
        """Audits a QualificationReport; downgrades un-cited GREEN items to YELLOW and flags policy exclusions."""
        from engines.qualifier.core.context_pack import red_flag_rules

        warnings: List[str] = []
        require_citations = self.cfg.get("override_governance", {}).get("require_citations_for_green", True)
        policy_rules = red_flag_rules(self.cfg, self._knowledge or current_knowledge())

        for item in report.requirements:
            req_low = item.requirement_text.lower()
            for rule in policy_rules:
                pats = [str(p).lower().strip() for p in (rule.get("patterns") or []) if str(p).strip()]
                if any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", req_low) for p in pats):
                    label = str(rule.get("label") or "Policy Exclusion")
                    if item.status == TrafficLight.GREEN:
                        item.status = TrafficLight.YELLOW if str(rule.get("severity")).upper() == "YELLOW" else TrafficLight.RED
                        item.gap_reason = (
                            (item.gap_reason or "")
                            + f" [POLICY RED-FLAG: Conflicts with company policy '{label}'.]"
                        ).strip()
                        warnings.append(f"{item.req_id}: Downgraded GREEN -> {item.status.value} (matches policy rule '{label}').")
                    elif "POLICY RED-FLAG" not in (item.gap_reason or ""):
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

        # A downgrade above can change the verdict: re-apply the one rule (NO-GO only for an unmet eligibility gate).
        verdict = verdict_for(report.requirements)
        if verdict != str(report.recommendation or "").upper():
            warnings.append(f"Recommendation {report.recommendation} -> {verdict} after the guardrails.")
            report.recommendation = verdict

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


# Eligibility gates are tests of the bidder itself (registration, tax, licences and certificates held, experience,
# turnover, authorisations, declarations). What the solution must do, how the bid is submitted and the commercial
# terms are never gates: they are delivered, prepared or accepted, and never stop a proposal on their own.
GATE_CATEGORIES = {"statutory", "financial", "experience", "eligibility", "legal", "certification", "registration",
                   "oem", "authorisation", "authorization"}
NEVER_GATE_CATEGORIES = {"technical", "security", "service levels", "submission", "commercial"}


def gate_for(category: Any, gate: Optional[bool]) -> bool:
    """Whether a MANDATORY requirement is an eligibility gate, decided strictly: never for scope, submission or
    commercial categories; for bidder categories unless the model said it is not pass/fail; for any other category
    only when the model said it is. Reports written before gates were marked (gate None) follow the same rule."""
    cat = str(category or "").strip().lower()
    if cat in NEVER_GATE_CATEGORIES:
        return False
    if cat in GATE_CATEGORIES:
        return gate is not False
    return gate is True


def is_gate(item: Any) -> bool:
    """An eligibility gate: a pass/fail MANDATORY requirement about the bidder (the bid is rejected without it)."""
    return _value(item.priority) == "MANDATORY" and gate_for(item.category, item.gate)


def needs_team_question(item: Any) -> bool:
    """The team must answer for an eligibility gate that is not confirmed, and for any MANDATORY scope requirement
    the company clearly cannot meet (RED)."""
    if _value(item.priority) != "MANDATORY" or _value(item.status) == "GREEN":
        return False
    return is_gate(item) or _value(item.status) == "RED"


def verdict_for(requirements: List[Any]) -> str:
    """The one Go/No-Go rule (three levels): NO-GO only when an eligibility gate is RED (the one thing that blocks a
    proposal); GO when every eligibility gate is GREEN; otherwise CONDITIONAL GO, which starts the proposal with the
    open items flagged (mandatory scope items, even RED ones, are addressed in the proposal). DESIRABLE items never
    decide it. With no gate found, the verdict stays CONDITIONAL GO."""
    gates = [r for r in requirements if is_gate(r)]
    if any(_value(r.status) == "RED" for r in gates):
        return "NO-GO"
    return "GO" if gates and all(_value(r.status) == "GREEN" for r in gates) else "CONDITIONAL GO"


def verdict_of_report(report: Dict[str, Any]) -> str:
    """`verdict_for` over a stored report's requirements (01_qualification.json), so an older report follows the
    current rule without re-qualifying."""
    from types import SimpleNamespace

    items = [SimpleNamespace(priority=str(r.get("priority") or "MANDATORY").upper(), status=str(r.get("status") or "").upper(),
                             category=r.get("category"), gate=r.get("gate"))
             for r in report.get("requirements") or [] if isinstance(r, dict)]
    return verdict_for(items)


def _value(field: Any) -> str:
    """An enum's value or a plain string, upper-cased (works for report models and for stored JSON)."""
    return str(getattr(field, "value", field) or "").strip().upper()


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
        if needs_team_question(item) and item.req_id not in questions_blob:
            raise ValueError(f"Human clarification question missing for {item.req_id}")

    summary.append(f"Validated {len(report.requirements)} unique requirement(s).")
    return summary


def verify_requirement_id_coverage(source_ids: Set[str], downstream_ids: Set[str]) -> None:
    """Ensures no requirement IDs from Gate 1 are silently dropped downstream."""
    missing = sorted(source_ids - downstream_ids)
    if missing:
        raise ValueError(f"Downstream artifact is missing requirement ID(s): {missing}")
