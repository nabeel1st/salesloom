"""Strict Pydantic v2 data contracts passed between modules and agents."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


class PipelineStage(str, Enum):
    QUALIFICATION = "QUALIFICATION"
    ANALYSIS = "ANALYSIS"
    MASTER_PLAN = "MASTER_PLAN"
    DRAFTING = "DRAFTING"
    FINAL_REVIEW = "FINAL_REVIEW"
    COMPLETED = "COMPLETED"


LEGACY_STAGE_ALIASES: Dict[str, str] = {
    "GATE_1_QUALIFY": PipelineStage.QUALIFICATION.value,
    "STAGE_2_ANALYZE": PipelineStage.ANALYSIS.value,
    "GATE_2_PLAN": PipelineStage.MASTER_PLAN.value,
    "STAGE_3_DRAFT": PipelineStage.DRAFTING.value,
    "GATE_3_DRAFT": PipelineStage.FINAL_REVIEW.value,
}


def normalize_pipeline_stage(value: Any) -> Any:
    """Maps legacy GATE_*/STAGE_* enum strings onto semantic PipelineStage values."""
    if isinstance(value, str):
        key = value.strip().upper()
        if key in LEGACY_STAGE_ALIASES:
            return LEGACY_STAGE_ALIASES[key]
        if key in PipelineStage.__members__:
            return key
    return value


class StageRunStatus(str, Enum):
    NOT_STARTED = "NOT_STARTED"
    RUNNING = "RUNNING"
    AWAITING_GATE = "AWAITING_GATE"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class StageRunRecord(BaseModel):
    status: StageRunStatus = StageRunStatus.NOT_STARTED
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    attempts: int = 0
    artifacts: List[str] = Field(default_factory=list)
    token_usage: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None


PIPELINE_STAGE_CATALOG: List[Dict[str, Any]] = [
    {
        "id": PipelineStage.QUALIFICATION.value,
        "step_number": 1,
        "label": "1. Qualification (Gate 1)",
        "short_label": "1. Qualification",
        "is_gate": True,
        "gate_name": "Gate 1: Go/No-Go Sign-Off",
        "auto_advance": False,
        "owner_agent": "rfp-qualifier",
        "outputs": ["01_overview_and_gaps.md", "01_qualification.json"],
        "description": "Assess RFP requirements against local company truth and sign off Go/No-Go.",
    },
    {
        "id": PipelineStage.ANALYSIS.value,
        "step_number": 2,
        "label": "2. Requirements & Plan",
        "short_label": "2. Requirements",
        "is_gate": False,
        "gate_name": None,
        "auto_advance": True,
        "owner_agent": "proposal-engine",
        "outputs": ["02_compliance_matrix.md", "03_proposal_plan.md"],
        "description": "Extract every RFP requirement (quotes verified), map it to company evidence and draft the proposal plan; auto-advances to Gate 2.",
    },
    {
        "id": PipelineStage.MASTER_PLAN.value,
        "step_number": 3,
        "label": "3. Plan & Inputs (Gate 2)",
        "short_label": "3. Plan & Inputs",
        "is_gate": True,
        "gate_name": "Gate 2: Plan & Inputs Sign-Off",
        "auto_advance": False,
        "owner_agent": "proposal-engine",
        "outputs": ["03_proposal_plan.md"],
        "description": "Review the outline, brief and requirement assignment; enter prices, timeline and team; approve the plan.",
    },
    {
        "id": PipelineStage.DRAFTING.value,
        "step_number": 4,
        "label": "4. Writing & Checks",
        "short_label": "4. Writing",
        "is_gate": False,
        "gate_name": None,
        "auto_advance": True,
        "owner_agent": "proposal-engine",
        "outputs": ["04_checks.md"],
        "description": "Write each section from company evidence (external view) and bid inputs, then check citations, numbers, prices and coverage; auto-advances to Gate 3.",
    },
    {
        "id": PipelineStage.FINAL_REVIEW.value,
        "step_number": 5,
        "label": "5. Review (Gate 3)",
        "short_label": "5. Review",
        "is_gate": True,
        "gate_name": "Gate 3: Final Proposal Sign-Off",
        "auto_advance": False,
        "owner_agent": "proposal-engine",
        "outputs": ["04_checks.md"],
        "description": "Edit, regenerate and approve each section; Gate 3 opens when every section is approved and no blocking check remains.",
    },
]


class TrafficLight(str, Enum):
    GREEN = "GREEN"     # Verified match with local citation
    YELLOW = "YELLOW"   # Missing company evidence / requires human input
    RED = "RED"         # Hard capability or policy mismatch


class RequirementPriority(str, Enum):
    MANDATORY = "MANDATORY"   # MUST / SHALL — affects Go/No-Go eligibility
    DESIRABLE = "DESIRABLE"   # SHOULD / PREFERRED — advisory warning only


class CitedEvidence(BaseModel):
    source_file: str
    section_path: str = "General"
    page_or_row: str = "N/A"
    snippet: str
    score: float = 0.0
    doc_date: Optional[str] = None
    doc_version: Optional[str] = None
    lifecycle_status: str = "active"
    is_canonical: bool = False
    sensitivity_tier: str = "public_proposal_safe"
    is_older_version: bool = False
    document_id: Optional[str] = None
    redacted: bool = False

    def format_tag(self) -> str:
        return f"[source: {self.source_file}, {self.section_path}, {self.page_or_row}]"


class RequirementItem(BaseModel):
    req_id: str
    category: str = "General"
    priority: RequirementPriority = RequirementPriority.MANDATORY
    # MANDATORY only: True = eligibility gate (pass/fail: the bid is rejected without it), False = mandatory scope
    # (technical / service requirement). None in reports written before gates existed: every MANDATORY item is a gate.
    gate: Optional[bool] = None
    requirement_text: str
    rfp_quote: Optional[str] = None      # the RFP's own words (checked against the RFP when shown)
    quote_match: Optional[str] = None    # verified (found word for word) | closest (the RFP's nearest sentence: check it)
    found_by: Optional[str] = None       # extraction | completeness_check (added by the second look at uncovered lines)
    description: Optional[str] = None    # plain-English explanation of what is asked
    rfp_citation: str
    status: TrafficLight = TrafficLight.YELLOW
    company_evidence: List[CitedEvidence] = Field(default_factory=list)
    gap_reason: Optional[str] = None
    recommended_action: Optional[str] = None


class QualificationReport(BaseModel):
    rfp_id: str
    project_title: str
    client_name: str = "Unknown Client"
    submission_deadline: Optional[str] = None
    executive_summary: str
    key_facts_and_figures: Dict[str, Any] = Field(default_factory=dict)
    recommendation: str = "NO-GO"  # GO or NO-GO
    requirements: List[RequirementItem] = Field(default_factory=list)
    approaches_and_options: List[str] = Field(default_factory=list)
    open_questions_for_team: List[str] = Field(default_factory=list)
    risk_acknowledged: bool = False


class GateAuditEntry(BaseModel):
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    from_stage: PipelineStage
    to_stage: PipelineStage
    action: str
    human_edited_files: List[str] = Field(default_factory=list)
    notes: str = ""

    @model_validator(mode="before")
    @classmethod
    def _normalize_legacy_stages(cls, data: Any) -> Any:
        if isinstance(data, dict):
            updated = dict(data)
            if "from_stage" in updated:
                updated["from_stage"] = normalize_pipeline_stage(updated["from_stage"])
            if "to_stage" in updated:
                updated["to_stage"] = normalize_pipeline_stage(updated["to_stage"])
            return updated
        return data


class WorkspaceState(BaseModel):
    description: str = (
        "Authoritative workspace lifecycle state, current pipeline stage, per-stage run status, "
        "qualification decision, SHA-256 artifact hashes, and audit trail."
    )
    rfp_id: str
    source_filename: str
    source_files: List[Dict[str, Any]] = Field(default_factory=list)
    source_sha256: Optional[str] = None
    intake_status: str = "READY"  # QUEUED | PARSING | RETRIEVING_KB | GENERATING_DOCS | VALIDATING | READY_FOR_GATE_1 | FAILED | READY
    intake_error: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    current_stage: PipelineStage = PipelineStage.QUALIFICATION
    qualification_decision: str = "PENDING"  # PENDING | GO | NO-GO
    human_remarks: str = ""
    risk_acknowledged: bool = False
    override_count: int = 0
    architect_writer_loops: int = 0
    stage_runs: Dict[str, StageRunRecord] = Field(default_factory=dict)
    artifact_hashes: Dict[str, str] = Field(default_factory=dict)
    discovery_metadata: Dict[str, Any] = Field(default_factory=dict)
    audit_log: List[GateAuditEntry] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalize_legacy_state(cls, data: Any) -> Any:
        if isinstance(data, dict):
            updated = dict(data)
            if "current_stage" in updated:
                updated["current_stage"] = normalize_pipeline_stage(updated["current_stage"])
            raw_runs = updated.get("stage_runs")
            normalized_runs: Dict[str, Any] = (
                {normalize_pipeline_stage(k): v for k, v in raw_runs.items()}
                if isinstance(raw_runs, dict)
                else {}
            )
            for stage in (
                PipelineStage.QUALIFICATION.value,
                PipelineStage.ANALYSIS.value,
                PipelineStage.MASTER_PLAN.value,
                PipelineStage.DRAFTING.value,
                PipelineStage.FINAL_REVIEW.value,
            ):
                normalized_runs.setdefault(stage, {"status": StageRunStatus.NOT_STARTED.value})
            updated["stage_runs"] = normalized_runs
            return updated
        return data


# ---------------------------------------------------------------------------
# Strict Configuration Models
# ---------------------------------------------------------------------------


class SystemConfig(BaseModel):
    name: str
    version: str
    environment: str = "local"


class LLMConfig(BaseModel):
    provider: str = "groq"
    mode: str = "groq-direct"  # groq-direct | openclaw
    default_model: str = "qwen/qwen3.6-27b"
    modules: Dict[str, str] = Field(default_factory=dict)
    models: Dict[str, str] = Field(default_factory=dict)
    tier_profile: str = "developer"  # developer (paid) | free
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    max_chunk_tokens: int = Field(default=48000, ge=1000)


class PathsConfig(BaseModel):
    # Company knowledge paths live in engines/knowledge/config.yaml.
    templates_dir: str = "company_data/templates"
    workspaces_dir: str = "workspaces"
    tenders_dir: str = "engines/discovery/data"


class ModulesConfig(BaseModel):
    enabled: List[str] = Field(default_factory=list)


class GlobalConfig(BaseModel):
    system: SystemConfig
    llm: LLMConfig = Field(default_factory=LLMConfig)
    paths: PathsConfig = Field(default_factory=PathsConfig)
    modules: ModulesConfig = Field(default_factory=ModulesConfig)


class PipelineConfig(BaseModel):
    stages: List[PipelineStage]
    auto_advance_stages: List[PipelineStage] = Field(default_factory=list)
    human_gates: List[PipelineStage] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalize_config_stages(cls, data: Any) -> Any:
        if isinstance(data, dict):
            updated = dict(data)
            for key in ("stages", "auto_advance_stages", "human_gates"):
                if isinstance(updated.get(key), list):
                    updated[key] = [normalize_pipeline_stage(item) for item in updated[key]]
            return updated
        return data


class CoreConfig(BaseModel):
    pipeline: PipelineConfig
    hooks: Dict[str, List[str]] = Field(default_factory=dict)

    @field_validator("hooks")
    @classmethod
    def validate_hook_callables(cls, v: Dict[str, List[str]]) -> Dict[str, List[str]]:
        pattern = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_][\w]*$")
        for event, callables in v.items():
            for dotted in callables:
                if not pattern.match(dotted):
                    raise ValueError(
                        f"Invalid hook callable '{dotted}' for event '{event}'; expected 'module.submodule:callable_name'."
                    )
        return v


# ---------------------------------------------------------------------------
# Structured Ingestion Models (Step 1 Layer B)
# ---------------------------------------------------------------------------


class ExtractedFigures(BaseModel):
    dates: List[str] = Field(default_factory=list)
    monetary_and_metrics: List[str] = Field(default_factory=list)
    contacts: List[str] = Field(default_factory=list)


class ExtractedSection(BaseModel):
    section_id: str = ""
    title: str
    level: int = Field(ge=1, le=6)
    citation: str
    content: str = ""


class ExtractedTable(BaseModel):
    table_id: str
    parent_section: str = "Overview"
    citation: str
    headers: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)
    row_count: int = Field(ge=0)
    markdown: str


class ParsedDocument(BaseModel):
    description: str = (
        "Verbatim RFP parse metadata containing extracted figures, section hierarchy, "
        "full tables, parser warnings, and reader telemetry."
    )
    source_filename: str
    file_type: str
    page_or_sheet_count: int = Field(ge=1)
    word_count: int = Field(default=0, ge=0)
    extracted_figures: ExtractedFigures = Field(default_factory=ExtractedFigures)
    markdown_text: str = ""
    sections: List[ExtractedSection] = Field(default_factory=list)
    tables: List[ExtractedTable] = Field(default_factory=list)
    extraction_telemetry: Optional[Dict[str, Any]] = None
    warnings: List[str] = Field(default_factory=list)


WORKSPACE_FILE_DESCRIPTIONS: Dict[str, str] = {
    "00_parsed_rfp.md": "Doc 2 (RFP Ground Truth): 100% unaltered verbatim client solicitation pages & tables + Gate 1 human clarifications addendum, locked on Gate 1 approval.",
    "00_parsed_structure.json": "Compact structural metadata (page counts, sections, tables, key figures, scan warnings) locked on Gate 1 approval.",
    "01_overview_and_gaps.md": "Consolidated Gate 1 Deliverable: Executive Summary, Opportunity Snapshot, Evaluation Strategy, Traffic-Light Requirements & Gaps ([Page N] / [source: ...]), Best Experiences & Bid Advice.",
    "01_qualification.json": "Machine-validated Gate 1 Traffic-Light Matrix JSON enforcing local citation grounding.",
    "02_compliance_matrix.md": "Stage 2: every RFP requirement (Gate 1 + extracted with verified quotes), its page and the company evidence found (read-only copy).",
    "03_proposal_plan.md": "Stage 3 (Gate 2): proposal outline, brief, win themes and the inputs needed from the bid team (read-only copy).",
    "04_checks.md": "Stages 4-5: blocking issues, warnings and requirement coverage of the written proposal (read-only copy).",
    "state.json": "Authoritative workspace state tracking current semantic stage, stage_runs telemetry, qualification decision, overrides, and audit log.",
    "events.jsonl": "Append-only JSONL audit trail of workspace creation, stage runs, evidence uploads, gate transitions, and exports.",
    "messages.jsonl": "Append-only JSONL log of structured inter-agent questions and escalations.",
    "manifest.json": "SHA-256 manifest of exported proposal files (or of uploaded evidence files per requirement ID).",
}

# Exported proposals are named after the RFP: "TP - <RFP name>.docx" (technical), "FP - <RFP name>.docx" (financial),
# "Proposal - <RFP name>.docx" (single document). Older exports used fixed names.
_PROPOSAL_FILE_DESCRIPTIONS = {
    "TP - ": "Client-ready Technical Proposal (approved sections, no internal markers).",
    "FP - ": "Client-ready Commercial & Financial Proposal (scope, delivery and terms framework; price schedule built from bid inputs).",
    "Proposal - ": "Client-ready proposal (single document).",
    "Technical_Proposal.": "Client-ready Technical Proposal (older export name).",
    "Financial_Proposal.": "Client-ready Financial Proposal (older export name).",
}


def describe_workspace_file(name: str, default: str) -> str:
    if name in WORKSPACE_FILE_DESCRIPTIONS:
        return WORKSPACE_FILE_DESCRIPTIONS[name]
    if name.lower().endswith((".docx", ".pdf")):
        for prefix, text in _PROPOSAL_FILE_DESCRIPTIONS.items():
            if name.startswith(prefix):
                return text
    return default
