"""Department 4 — Qualification, Go/No-Go Engine & Citation Guardrails (`engines/qualifier/`)."""

from engines.qualifier.core.benchmark import run_qualifier_benchmarks
from engines.qualifier.core.context_pack import QualificationPack, QualificationPackAssembler
from engines.qualifier.core.doc_reader import DocReader, ParsedChunk, chunk_markdown
from engines.qualifier.core.engine import QualificationEngine, QualificationRunResult
from engines.qualifier.core.renderer import (
    format_display_req_id,
    md_cell,
    render_overview_and_gaps_md,
)
from engines.qualifier.core.validator import (
    QualificationValidator,
    enforce_qualification_invariants,
    hook_validate_qualification,
    load_qualifier_settings,
    verify_requirement_id_coverage,
)

__all__ = [
    "DocReader",
    "ParsedChunk",
    "QualificationEngine",
    "QualificationPack",
    "QualificationPackAssembler",
    "QualificationRunResult",
    "QualificationValidator",
    "chunk_markdown",
    "enforce_qualification_invariants",
    "hook_validate_qualification",
    "format_display_req_id",
    "load_qualifier_settings",
    "md_cell",
    "render_overview_and_gaps_md",
    "run_qualifier_benchmarks",
    "verify_requirement_id_coverage",
]
