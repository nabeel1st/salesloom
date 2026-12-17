"""Pydantic v2 contracts and shared YAML config loaders for `engines/rag/`."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from server.shared.io import load_yaml_safe


def load_rag_settings(root_dir: Path | str) -> Dict[str, Any]:
    """Loads `engines/rag/config/settings.yaml` cleanly."""
    return load_yaml_safe(Path(root_dir) / "engines" / "rag" / "config" / "settings.yaml")


def load_governance_config(root_dir: Path | str) -> Dict[str, Any]:
    """Loads PII placeholder & sensitivity tier rules from `engines/rag/config/governance.yaml`."""
    return load_yaml_safe(Path(root_dir) / "engines" / "rag" / "config" / "governance.yaml")


def load_schema_adapters_config(root_dir: Path | str) -> Dict[str, Any]:
    """Loads generic JSON tree field hints from `engines/rag/config/schema_adapters.yaml`."""
    return load_yaml_safe(Path(root_dir) / "engines" / "rag" / "config" / "schema_adapters.yaml")


def resolve_rag_paths(root_dir: Path | str) -> Dict[str, Path]:
    """Resolves `authoritative_dir`, `historical_dir`, and `index_dir` consistently across RAG components."""
    base = Path(root_dir).resolve()
    global_paths = load_yaml_safe(base / "config.yaml").get("paths") or {}
    sync_cfg = load_rag_settings(base).get("sync") or {}

    auth_rel = str(
        global_paths.get("authoritative_dir")
        or sync_cfg.get("authoritative_dir")
        or "engines/rag/data/authoritative"
    )
    hist_rel = str(
        global_paths.get("knowledge_base_dir")
        or sync_cfg.get("historical_dir")
        or "engines/rag/data/historical"
    )
    idx_rel = str(
        global_paths.get("index_dir")
        or sync_cfg.get("index_dir")
        or "engines/rag/data/.index"
    )
    return {
        "authoritative_dir": (base / auth_rel).resolve(),
        "historical_dir": (base / hist_rel).resolve(),
        "index_dir": (base / idx_rel).resolve(),
    }


class RegexPiiRule(BaseModel):
    name: str
    pattern: str
    placeholder: str = "[REDACTED]"


class GovernanceAudit(BaseModel):
    """Transparent telemetry of zero-leakage filtering applied on every RAG query or sync."""

    consumer_profile: str
    total_candidates: int = 0
    returned_count: int = 0
    blocked_by_sensitivity: int = 0
    anonymized_count: int = 0
    pii_redactions_applied: int = 0
    older_version_hits: int = 0
    blocked_tiers: List[str] = Field(default_factory=list)


class RagCard(BaseModel):
    """Normalized atomic unit produced by JSON section-tree or document parsing."""

    chunk_id: str
    section_path: str
    page_or_row: str
    text: str
    doc_date: Optional[str] = None
    doc_version: Optional[str] = None
    doc_type: str = "general"
    document_id: Optional[str] = None
    sensitivity_tier: str = "public_proposal_safe"
    is_older_version: bool = False
    ocr_required: bool = False
    redacted: bool = False
