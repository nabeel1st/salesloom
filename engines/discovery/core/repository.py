"""Unified SQLAlchemy ORM, Path-safe source loader, transactional batch archive & recipes."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse
import uuid

from sqlalchemy import DateTime, Engine, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship
import yaml

from server.core.database import Base, init_database, resolve_database_url
from server.shared.io import atomic_write_json, load_yaml_safe, read_json_safe
from server.shared.paths import validate_external_url
from engines.discovery.core.filters import parse_tender_date
from engines.discovery.core.schemas import (
    AuthMode,
    CrawlJobRun,
    DiscoveryDictionaries,
    DomainFilterStatus,
    DomainFilterVerdict,
    PortalRecipe,
    PortalSource,
    PortalSourceCatalog,
    ScrapedListing,
    SourceFetchStatus,
    TenderArchiveRecord,
    TenderLifecycleStatus,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def load_discovery_settings(root_dir: Path | str) -> Dict[str, Any]:
    """Loads settings cleanly from `engines/discovery/config/settings.yaml`."""
    return load_yaml_safe(Path(root_dir) / "engines" / "discovery" / "config" / "settings.yaml")


def _cfg(root_dir: Path | str) -> Dict[str, Any]:
    return load_discovery_settings(root_dir)


def discovery_database_url(root_dir: Path | str) -> str:
    """The discovery index URL from `storage.tenders_dir` + `storage.database_filename` (default SQLite file)."""
    stor = _cfg(root_dir).get("storage") or {}
    rel = f"{stor.get('tenders_dir', 'engines/discovery/data')}/{stor.get('database_filename', 'discovery.db')}"
    return resolve_database_url(Path(root_dir), rel)


def resolve_discovery_data_dir(root_dir: Path | str) -> Path:
    """Returns the Agent 0 data directory `<root>/engines/discovery/data` with subdirectories."""
    base = Path(root_dir).resolve()
    rel = str(_cfg(base).get("storage", {}).get("tenders_dir", "engines/discovery/data"))
    target = base / rel
    for sub in ("portals", "recipes", "filtered", "logs", "snapshots"):
        (target / sub).mkdir(parents=True, exist_ok=True)
    return target


# ===========================================================================
# SECTION 1: SQLAlchemy 2.0 ORM Tables
# ===========================================================================


class PortalSourceRow(Base):
    __tablename__ = "portal_sources"

    portal_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    province: Mapped[str] = mapped_column(String(80), default="Federal")
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    fetch_method: Mapped[str] = mapped_column(String(32), default="playwright")
    auth_mode: Mapped[str] = mapped_column(String(32), default="public")
    enabled: Mapped[int] = mapped_column(Integer, default=1)
    preserve_previous_on_failure: Mapped[int] = mapped_column(Integer, default=1)
    allowed_domains_json: Mapped[str] = mapped_column(Text, default="[]")
    last_status: Mapped[str] = mapped_column(String(32), default="pending")
    last_error: Mapped[str] = mapped_column(Text, default="")
    last_crawled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    portal_category: Mapped[str] = mapped_column(String(24), default="public")
    max_pages: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    health_flag: Mapped[str] = mapped_column(String(40), default="")


class TenderRow(Base):
    __tablename__ = "tenders"
    __table_args__ = (
        UniqueConstraint("portal_id", "dedup_key", name="uq_tender_portal_dedup"),
        Index("ix_tenders_l1", "l1_status"),
        Index("ix_tenders_deadline", "deadline"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    portal_id: Mapped[str] = mapped_column(ForeignKey("portal_sources.portal_id", ondelete="CASCADE"), index=True)
    dedup_key: Mapped[str] = mapped_column(String(64), nullable=False)
    tender_ref: Mapped[str] = mapped_column(String(160), default="")
    title: Mapped[str] = mapped_column(Text, nullable=False)
    organization: Mapped[str] = mapped_column(String(240), default="")
    category: Mapped[str] = mapped_column(String(160), default="")
    published_date: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    published_at_iso: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    deadline: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    deadline_iso: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    detail_url: Mapped[str] = mapped_column(Text, nullable=False)
    archive_dir: Mapped[str] = mapped_column(Text, default="")
    lifecycle_status: Mapped[str] = mapped_column(String(32), default=TenderLifecycleStatus.DISCOVERED.value)
    l1_status: Mapped[str] = mapped_column(String(40), default=DomainFilterStatus.PENDING.value)
    l1_score: Mapped[float] = mapped_column(Float, default=0.0)
    l1_matched_terms_json: Mapped[str] = mapped_column(Text, default="[]")
    l1_reason: Mapped[str] = mapped_column(Text, default="")
    l1_signals_json: Mapped[str] = mapped_column(Text, default="{}")
    promoted_rfp_id: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    last_sweep_id: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    retention_keep_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, onupdate=_utc_now)
    attachments: Mapped[List["AttachmentRow"]] = relationship(back_populates="tender", cascade="all, delete-orphan")


class AttachmentRow(Base):
    __tablename__ = "tender_attachments"
    __table_args__ = (UniqueConstraint("tender_id", "version", "sha256", name="uq_attachment_ver_sha"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[int] = mapped_column(ForeignKey("tenders.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    filename: Mapped[str] = mapped_column(String(260), nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    downloaded_at: Mapped[str] = mapped_column(String(64), default="")
    tender: Mapped[TenderRow] = relationship(back_populates="attachments")


class CrawlRunRow(Base):
    __tablename__ = "crawl_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    portal_id: Mapped[str] = mapped_column(String(80), index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    fetch_method_used: Mapped[str] = mapped_column(String(32), default="playwright")
    listings_found: Mapped[int] = mapped_column(Integer, default=0)
    in_domain_count: Mapped[int] = mapped_column(Integer, default=0)
    ignored_count: Mapped[int] = mapped_column(Integer, default=0)
    attachments_downloaded: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[str] = mapped_column(String(64), nullable=False)
    finished_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class PortalRecipeRow(Base):
    __tablename__ = "portal_recipes"

    portal_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    recipe_json: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="approved")
    success_count: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class HtmlSnapshotRow(Base):
    __tablename__ = "html_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    portal_id: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    crawl_run_id: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    final_url: Mapped[str] = mapped_column(Text, nullable=False)
    http_status: Mapped[int] = mapped_column(Integer, default=200)
    fetch_method: Mapped[str] = mapped_column(String(32), default="playwright")
    byte_length: Mapped[int] = mapped_column(Integer, default=0)
    gzip_path: Mapped[str] = mapped_column(Text, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class TenderEvaluationRow(Base):
    __tablename__ = "tender_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dedup_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    portal_id: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    predicted_l1_status: Mapped[str] = mapped_column(String(40), nullable=False)
    predicted_l1_score: Mapped[float] = mapped_column(Float, default=0.0)
    human_label: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    config_version: Mapped[str] = mapped_column(String(64), default="settings_v1")
    reviewer: Mapped[str] = mapped_column(String(80), default="human")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)


class ChangeProposalRow(Base):
    __tablename__ = "change_proposals"

    proposal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    target_type: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    target_id: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    proposed_by: Mapped[str] = mapped_column(String(80), default="agent-0")
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    validation_report_json: Mapped[str] = mapped_column(Text, default="{}")
    before_json: Mapped[str] = mapped_column(Text, default="{}")
    after_json: Mapped[str] = mapped_column(Text, default="{}")
    notes: Mapped[str] = mapped_column(Text, default="")
    approved_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    applied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class CompanyCapabilityRow(Base):
    __tablename__ = "company_capabilities"

    capability_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    category: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="verified", index=True)  # verified | yellow_gap | excluded
    version: Mapped[int] = mapped_column(Integer, default=1)
    approved: Mapped[int] = mapped_column(Integer, default=1)
    source_ref: Mapped[str] = mapped_column(String(160), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, onupdate=_utc_now)


# ===========================================================================
# SECTION 2: Path-Safe Portal Seeds & Credentials
# ===========================================================================


def _parse_lenient_source_list(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return []
    stripped = raw.rstrip(",")
    for payload in (raw, stripped if stripped.startswith("[") else f"[{stripped.rstrip('],')}]"):
        try:
            parsed = json.loads(payload)
            if isinstance(parsed, list):
                return [x for x in parsed if isinstance(x, dict)]
            if isinstance(parsed, dict) and isinstance(parsed.get("sources"), list):
                return [x for x in parsed["sources"] if isinstance(x, dict)]
        except json.JSONDecodeError:
            continue
    return []


def load_discovery_dictionaries(root_dir: Path | str) -> DiscoveryDictionaries:
    """Loads editable keywords, WAF markers, and extractor dictionaries from `config/dictionaries.yaml`."""
    base = Path(root_dir)
    files_cfg = _cfg(base).get("files", {})
    rel = str(files_cfg.get("dictionaries_file", "engines/discovery/config/dictionaries.yaml"))
    raw = load_yaml_safe(base / rel)
    return DiscoveryDictionaries.model_validate(raw) if raw else DiscoveryDictionaries()


def _normalize_portal_entry(raw: Dict[str, Any], overrides: Dict[str, str], *, resolve_dns: bool) -> Optional[PortalSource]:
    pid = str(raw.get("portal_id") or raw.get("id") or "").strip()
    url = str(overrides.get(pid) or raw.get("sourceUrl") or raw.get("source_url") or raw.get("primarySourceUrl") or "").strip()
    if not pid or not url:
        return None
    valid_url = validate_external_url(url, resolve_dns=resolve_dns)
    host = (urlparse(valid_url).hostname or "").lower()
    explicit = raw.get("allowed_domains")
    domains = [str(d).strip().lower() for d in explicit if str(d).strip()] if isinstance(explicit, list) and explicit else ([host] if host else [])
    try:
        auth_mode = AuthMode(str(raw.get("auth_mode") or "public").strip().lower())
    except ValueError:
        auth_mode = AuthMode.PUBLIC
    return PortalSource(
        portal_id=pid,
        label=str(raw.get("label") or pid).strip(),
        province=str(raw.get("province") or "Federal").strip(),
        source_url=valid_url,
        fetch_method=str(raw.get("fetch_method") or raw.get("fetchMethod") or "playwright").strip().lower(),
        auth_mode=auth_mode,
        enabled=bool(raw.get("enabled", True)),
        preserve_previous_on_failure=bool(raw.get("preserve_previous_on_failure", raw.get("preservePreviousOnNoActive", True))),
        allowed_domains=domains,
        credential_ref=raw.get("credential_ref"),
        portal_category=str(raw.get("portal_category") or ("public" if auth_mode == AuthMode.PUBLIC else "private")).strip().lower(),
        max_pages=int(raw["max_pages"]) if raw.get("max_pages") is not None else None,
        health_flag=str(raw.get("health_flag") or "").strip().lower(),
    )


def _write_sources_catalog(target: Path, catalog: PortalSourceCatalog) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": catalog.schema_version,
        "sources": [{**s.model_dump(), "auth_mode": s.auth_mode.value} for s in catalog.sources],
    }
    tmp = target.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
    tmp.replace(target)
    return target


def load_portal_sources(
    root_dir: Path | str,
    *,
    include_seed_file: bool = True,
    only_enabled: bool = False,
    resolve_dns: bool = False,
) -> List[PortalSource]:
    """Loads validated procurement portals from `sources.yaml` and optional custom sources."""
    base = Path(root_dir)
    cfg = _cfg(base)
    files_cfg = cfg.get("files", {})
    sources_cfg = cfg.get("sources", {})
    overrides: Dict[str, str] = sources_cfg.get("url_overrides") or {}
    merged: Dict[str, PortalSource] = {}

    if include_seed_file:
        sources_yaml_path = base / str(files_cfg.get("sources_file", "engines/discovery/config/sources.yaml"))
        raw_yaml = load_yaml_safe(sources_yaml_path)
        for raw in raw_yaml.get("sources") or []:
            if isinstance(raw, dict):
                norm = _normalize_portal_entry(raw, overrides, resolve_dns=resolve_dns)
                if norm is not None:
                    merged[norm.portal_id] = norm
        # Optional legacy seed fallback when sources.yaml hasn't been initialized in a minimal workspace
        legacy_rel = sources_cfg.get("seed_file")
        if not merged and legacy_rel:
            for raw in _parse_lenient_source_list(base / str(legacy_rel)):
                norm = _normalize_portal_entry(raw, overrides, resolve_dns=resolve_dns)
                if norm is not None:
                    merged[norm.portal_id] = norm

    custom_rel = files_cfg.get("custom_sources_file") or sources_cfg.get("custom_sources_file") or "engines/discovery/config/custom_sources.json"
    for raw in _parse_lenient_source_list(base / str(custom_rel)):
        norm = _normalize_portal_entry(raw, overrides, resolve_dns=resolve_dns)
        if norm is not None:
            merged[norm.portal_id] = norm

    values = list(merged.values())
    return [s for s in values if s.enabled] if only_enabled else values


def add_portal_source(
    root_dir: Path | str,
    source: PortalSource,
    *,
    session: Optional[Session] = None,
    resolve_dns: bool = False,
) -> Path:
    """Validates and inserts/updates a portal inside `engines/discovery/config/sources.yaml` (and SQLite if open)."""
    base = Path(root_dir)
    validate_external_url(source.source_url, resolve_dns=resolve_dns)
    if not source.allowed_domains:
        host = (urlparse(source.source_url).hostname or "").lower()
        if host:
            source.allowed_domains = [host]

    rel = str(_cfg(base).get("files", {}).get("sources_file", "engines/discovery/config/sources.yaml"))
    target = base / rel
    existing = load_portal_sources(base, include_seed_file=True, resolve_dns=False)
    by_id = {s.portal_id: s for s in existing}
    by_id[source.portal_id] = source
    _write_sources_catalog(target, PortalSourceCatalog(schema_version=1, sources=list(by_id.values())))
    if session is not None:
        upsert_portal_source(session, source)
    return target


def remove_portal_source(
    root_dir: Path | str,
    portal_id: str,
    *,
    session: Optional[Session] = None,
) -> bool:
    """Removes a portal by `portal_id` from `engines/discovery/config/sources.yaml` (returns True if removed)."""
    base = Path(root_dir)
    rel = str(_cfg(base).get("files", {}).get("sources_file", "engines/discovery/config/sources.yaml"))
    target = base / rel
    existing = load_portal_sources(base, include_seed_file=True, resolve_dns=False)
    remaining = [s for s in existing if s.portal_id != portal_id]
    if len(remaining) == len(existing):
        return False
    _write_sources_catalog(target, PortalSourceCatalog(schema_version=1, sources=remaining))
    if session is not None:
        row = session.get(PortalSourceRow, portal_id)
        if row is not None:
            row.enabled = 0
            session.flush()
    return True


def set_portal_enabled(
    root_dir: Path | str,
    portal_id: str,
    enabled: bool,
    *,
    session: Optional[Session] = None,
) -> PortalSource:
    """Enables or disables a portal dynamically without deleting its definition."""
    base = Path(root_dir)
    existing = {s.portal_id: s for s in load_portal_sources(base, include_seed_file=True, resolve_dns=False)}
    if portal_id not in existing:
        raise KeyError(f"Portal '{portal_id}' not found in sources registry.")
    target_src = existing[portal_id].model_copy(update={"enabled": enabled})
    add_portal_source(base, target_src, session=session)
    return target_src


def load_portal_credentials(
    root_dir: Path | str,
    portal_id: str,
    *,
    credential_ref: Optional[str] = None,
) -> Optional[Dict[str, str]]:
    """Loads optional gitignored credentials strictly in backend code; never leaked to LLM prompts."""
    from engines.discovery.core.auth import resolve_portal_credentials

    entry = resolve_portal_credentials(root_dir, portal_id, credential_ref=credential_ref)
    if isinstance(entry, dict) and entry.get("username") and entry.get("password"):
        return {"username": str(entry["username"]), "password": str(entry["password"])}
    return None


# ===========================================================================
# SECTION 3: Indexing, Disk Archive, Batch Recording & Recipes
# ===========================================================================


def compute_tender_dedup_key(portal_id: str, tender_ref: str, title: str, detail_url: str) -> str:
    clean_ref = re.sub(r"\s+", " ", tender_ref or "").strip().lower()
    clean_title = re.sub(r"\s+", " ", title or "").strip().lower()
    return hashlib.sha256(f"{portal_id.lower()}::{clean_ref or clean_title}::{(detail_url or '').strip()}".encode()).hexdigest()


def resolve_tender_archive_dir(
    tenders_root: Path, *, portal_id: str, reference_date_iso: Optional[str], title: str, dedup_key: str
) -> Path:
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    if reference_date_iso and re.match(r"^\d{4}-\d{2}", reference_date_iso.strip()):
        month = reference_date_iso.strip()[:7]
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "tender").lower()).strip("-")[:48] or "tender"
    safe_portal = re.sub(r"[^a-z0-9_-]+", "-", portal_id.lower()).strip("-") or "portal"
    return tenders_root / "portals" / safe_portal / month / f"{slug}__{dedup_key[:8]}"


def save_tender_archive_atomically(archive_dir: Path, record: TenderArchiveRecord) -> Path:
    (archive_dir / "files").mkdir(parents=True, exist_ok=True)
    record.updated_at = datetime.now(timezone.utc).isoformat()
    target = archive_dir / "tender_record.json"
    atomic_write_json(target, record.model_dump())
    return target


def upsert_portal_source(session: Session, source: PortalSource) -> PortalSourceRow:
    row = session.get(PortalSourceRow, source.portal_id) or PortalSourceRow(portal_id=source.portal_id)
    if row not in session:
        session.add(row)
    row.label, row.province, row.source_url = source.label, source.province, source.source_url
    row.fetch_method, row.auth_mode = source.fetch_method, source.auth_mode.value
    row.enabled = 1 if source.enabled else 0
    row.preserve_previous_on_failure = 1 if source.preserve_previous_on_failure else 0
    row.allowed_domains_json = json.dumps(source.allowed_domains)
    row.portal_category = str(source.portal_category or ("public" if source.auth_mode == AuthMode.PUBLIC else "private"))
    row.max_pages = source.max_pages
    row.health_flag = str(source.health_flag or "")
    session.flush()
    return row


def _normalize_published_iso(raw: Optional[str]) -> Optional[str]:
    parsed = parse_tender_date(raw)
    return parsed.isoformat() if parsed is not None else None


def _parse_json_str_list(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return [str(x) for x in data if str(x).strip()] if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def ensure_discovery_schema(engine: Engine) -> None:
    """Adds new non-breaking columns on existing SQLite DBs and backfills L1/L2 metadata."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as conn:
        cols = {str(r[1]) for r in conn.execute(text("PRAGMA table_info(tenders)")).fetchall()}
        if "published_at_iso" not in cols:
            conn.execute(text("ALTER TABLE tenders ADD COLUMN published_at_iso VARCHAR(32)"))
        if "deadline_iso" not in cols:
            conn.execute(text("ALTER TABLE tenders ADD COLUMN deadline_iso VARCHAR(32)"))
        if "last_sweep_id" not in cols:
            conn.execute(text("ALTER TABLE tenders ADD COLUMN last_sweep_id VARCHAR(80)"))
        if "retention_keep_until" not in cols:
            conn.execute(text("ALTER TABLE tenders ADD COLUMN retention_keep_until DATETIME"))
        if "l1_score" not in cols:
            conn.execute(text("ALTER TABLE tenders ADD COLUMN l1_score FLOAT DEFAULT 0.0"))
        if "l1_matched_terms_json" not in cols:
            conn.execute(text("ALTER TABLE tenders ADD COLUMN l1_matched_terms_json TEXT DEFAULT '[]'"))
        if "l1_signals_json" not in cols:
            conn.execute(text("ALTER TABLE tenders ADD COLUMN l1_signals_json TEXT DEFAULT '{}'"))

        # Clean up legacy L2 SQLite index and columns if migrating from pre-cleanup schema
        conn.execute(text("DROP INDEX IF EXISTS ix_tenders_l1_l2"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tenders_l1 ON tenders (l1_status)"))
        conn.execute(
            text("UPDATE tenders SET lifecycle_status = 'L1_PASSED' WHERE lifecycle_status = 'L2_SCORED'")
        )
        for legacy_col in ("l2_status", "l2_score", "l2_reason", "l2_model", "l2_checked_at", "l2_citations_json"):
            if legacy_col in cols:
                conn.execute(text(f"ALTER TABLE tenders DROP COLUMN {legacy_col}"))

        src_cols = {str(r[1]) for r in conn.execute(text("PRAGMA table_info(portal_sources)")).fetchall()}
        if "portal_category" not in src_cols:
            conn.execute(text("ALTER TABLE portal_sources ADD COLUMN portal_category VARCHAR(24) DEFAULT 'public'"))
        if "max_pages" not in src_cols:
            conn.execute(text("ALTER TABLE portal_sources ADD COLUMN max_pages INTEGER"))
        if "health_flag" not in src_cols:
            conn.execute(text("ALTER TABLE portal_sources ADD COLUMN health_flag VARCHAR(40) DEFAULT ''"))

        rec_cols = {str(r[1]) for r in conn.execute(text("PRAGMA table_info(portal_recipes)")).fetchall()}
        if "version" not in rec_cols:
            conn.execute(text("ALTER TABLE portal_recipes ADD COLUMN version INTEGER DEFAULT 1"))
        if "status" not in rec_cols:
            conn.execute(text("ALTER TABLE portal_recipes ADD COLUMN status VARCHAR(32) DEFAULT 'approved'"))

        pending = conn.execute(
            text("SELECT id, published_date FROM tenders WHERE published_date IS NOT NULL AND (published_at_iso IS NULL OR published_at_iso = '')")
        ).fetchall()
        for row_id, raw_pub in pending:
            iso = _normalize_published_iso(raw_pub)
            if iso:
                conn.execute(text("UPDATE tenders SET published_at_iso = :iso WHERE id = :id"), {"iso": iso, "id": row_id})

        pending_ddl = conn.execute(
            text("SELECT id, deadline FROM tenders WHERE deadline IS NOT NULL AND (deadline_iso IS NULL OR deadline_iso = '')")
        ).fetchall()
        for row_id, raw_ddl in pending_ddl:
            iso = _normalize_published_iso(raw_ddl)
            if iso:
                conn.execute(text("UPDATE tenders SET deadline_iso = :iso WHERE id = :id"), {"iso": iso, "id": row_id})

        # Backfill deterministic L1 scores for active rows migrated from pre-L1-score schemas
        pending_l1 = conn.execute(
            text(
                "SELECT id, title, category, l1_reason FROM tenders "
                "WHERE l1_status != 'IGNORED_OUT_OF_DOMAIN' AND (l1_score IS NULL OR l1_score = 0.0)"
            )
        ).fetchall()
        if pending_l1:
            from engines.discovery.core.filters import backfill_l1_score_from_metadata

            for row_id, title_txt, cat_txt, reason_txt in pending_l1:
                score_val, terms = backfill_l1_score_from_metadata(str(title_txt or ""), str(cat_txt or ""), str(reason_txt or ""))
                conn.execute(
                    text("UPDATE tenders SET l1_score = :sc, l1_matched_terms_json = :tm WHERE id = :id"),
                    {"sc": score_val, "tm": json.dumps(terms), "id": row_id},
                )


def init_discovery_database(root_dir: Path, database_url: Optional[str] = None) -> Engine:
    """Initializes discovery SQL tables and applies non-breaking schema migrations."""
    engine = init_database(root_dir, database_url=database_url)
    ensure_discovery_schema(engine)
    return engine


def upsert_scraped_listing(
    session: Session,
    listing: ScrapedListing,
    *,
    domain_verdict: Optional[DomainFilterVerdict] = None,
    last_sweep_id: Optional[str] = None,
) -> Tuple[TenderRow, bool]:
    dedup_key = compute_tender_dedup_key(listing.portal_id, listing.tender_ref, listing.title, listing.detail_url)
    row = session.execute(select(TenderRow).where(TenderRow.portal_id == listing.portal_id, TenderRow.dedup_key == dedup_key)).scalar_one_or_none()
    is_new = row is None
    if row is None:
        row = TenderRow(portal_id=listing.portal_id, dedup_key=dedup_key, detail_url=listing.detail_url)
        session.add(row)

    for attr in ("tender_ref", "title", "organization", "category", "published_date", "deadline", "detail_url"):
        setattr(row, attr, getattr(listing, attr))
    row.published_at_iso = _normalize_published_iso(listing.published_date)
    row.deadline_iso = _normalize_published_iso(listing.deadline)
    if last_sweep_id:
        row.last_sweep_id = last_sweep_id
    if domain_verdict is not None:
        row.l1_status, row.l1_reason = domain_verdict.status.value, domain_verdict.reason
        row.l1_score = float(domain_verdict.score_hint or 0.0)
        row.l1_matched_terms_json = json.dumps(domain_verdict.matched_include_terms or [])
        row.l1_signals_json = json.dumps(
            {
                "signals": domain_verdict.signal_breakdown.model_dump() if domain_verdict.signal_breakdown else {},
                "exclusions": [e.model_dump() for e in (domain_verdict.exclusion_findings or [])],
            }
        )
        if domain_verdict.status == DomainFilterStatus.IGNORED_OUT_OF_DOMAIN:
            row.lifecycle_status = TenderLifecycleStatus.IGNORED.value
        elif row.lifecycle_status == TenderLifecycleStatus.DISCOVERED.value:
            row.lifecycle_status = TenderLifecycleStatus.L1_PASSED.value
    session.flush()
    return row, is_new


def sync_archive_record_to_db(
    session: Session,
    record: TenderArchiveRecord,
    *,
    archive_dir: Path,
    last_sweep_id: Optional[str] = None,
) -> TenderRow:
    row = session.execute(select(TenderRow).where(TenderRow.portal_id == record.portal_id, TenderRow.dedup_key == record.dedup_key)).scalar_one_or_none()
    if row is None:
        row = TenderRow(portal_id=record.portal_id, dedup_key=record.dedup_key, title=record.title, detail_url=record.detail_url)
        session.add(row)

    for attr in ("tender_ref", "title", "organization", "category", "published_date", "deadline", "detail_url", "promoted_rfp_id"):
        setattr(row, attr, getattr(record, attr))
    row.published_at_iso = _normalize_published_iso(record.published_date)
    row.deadline_iso = _normalize_published_iso(record.deadline)
    if last_sweep_id:
        row.last_sweep_id = last_sweep_id
    row.archive_dir, row.lifecycle_status = str(archive_dir), record.lifecycle_status.value
    if record.domain_verdict is not None:
        row.l1_status, row.l1_reason = record.domain_verdict.status.value, record.domain_verdict.reason
        row.l1_score = float(record.domain_verdict.score_hint or 0.0)
        row.l1_matched_terms_json = json.dumps(record.domain_verdict.matched_include_terms or [])
        row.l1_signals_json = json.dumps(
            {
                "signals": record.domain_verdict.signal_breakdown.model_dump() if record.domain_verdict.signal_breakdown else {},
                "exclusions": [e.model_dump() for e in (record.domain_verdict.exclusion_findings or [])],
            }
        )
    session.flush()

    existing = {(a.version, a.sha256) for a in row.attachments}
    for att in record.attachments:
        if (att.version, att.sha256) not in existing:
            row.attachments.append(AttachmentRow(**att.model_dump()))
    session.flush()
    return row


def append_discovery_log(data_root: Path, event: Dict[str, Any]) -> Path:
    """Appends structured crawl/discovery telemetry to `engines/discovery/data/logs/crawl_runs.jsonl`."""
    log_path = Path(data_root) / "logs" / "crawl_runs.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"logged_at": _utc_now().isoformat(), **event}
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return log_path


def _row_to_dict(r: TenderRow) -> Dict[str, Any]:
    return {
        "portal_id": r.portal_id,
        "dedup_key": r.dedup_key,
        "tender_ref": r.tender_ref,
        "title": r.title,
        "organization": r.organization,
        "deadline": r.deadline,
        "deadline_iso": getattr(r, "deadline_iso", None),
        "detail_url": r.detail_url,
        "l1_status": r.l1_status,
        "l1_score": float(getattr(r, "l1_score", 0.0) or 0.0),
        "l1_matched_terms": _parse_json_str_list(getattr(r, "l1_matched_terms_json", "[]")),
        "l1_reason": r.l1_reason,
        "l1_signals": json.loads(getattr(r, "l1_signals_json", "{}") or "{}"),
        "lifecycle_status": r.lifecycle_status,
        "archive_dir": r.archive_dir,
    }


def query_tenders(
    session: Session,
    *,
    l1_status: Optional[str] = None,
    portal_id: Optional[str] = None,
    exclude_lifecycle: Optional[str] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    """Queries `discovery.db` dynamically by L1 status, portal, or lifecycle without extra JSON bloat."""
    stmt = select(TenderRow)
    if l1_status:
        stmt = stmt.where(TenderRow.l1_status == l1_status)
    if portal_id:
        stmt = stmt.where(TenderRow.portal_id == portal_id)
    if exclude_lifecycle:
        stmt = stmt.where(TenderRow.lifecycle_status != exclude_lifecycle)
    stmt = stmt.order_by(TenderRow.l1_score.desc(), TenderRow.updated_at.desc()).limit(limit)
    return [_row_to_dict(r) for r in session.execute(stmt).scalars().all()]


def rescore_l1_scores(session: Session, data_root: Path) -> Dict[str, Any]:
    """Re-scores every archived tender's Stage 1 match under the current formula, from the signals its record already
    holds (no re-screening, no network), then refreshes the operator snapshots. Run after the formula changes."""
    from engines.discovery.core.filters import DiscoveryDictionaries, rescore_l1_verdict

    concrete = {t.lower() for t in DiscoveryDictionaries().domain_keywords.concrete_tech_terms}
    changed = 0
    for row in session.execute(select(TenderRow).where(TenderRow.archive_dir.is_not(None))).scalars().all():
        rec_path = Path(row.archive_dir) / "tender_record.json"
        if not rec_path.is_file():
            continue
        record = TenderArchiveRecord.model_validate_json(rec_path.read_text(encoding="utf-8"))
        if record.domain_verdict is None:
            continue
        score = rescore_l1_verdict(record.domain_verdict, concrete)
        if abs(score - float(record.domain_verdict.score_hint or 0.0)) < 1e-6:
            continue
        record.domain_verdict.score_hint = score
        save_tender_archive_atomically(Path(row.archive_dir), record)
        sync_archive_record_to_db(session, record, archive_dir=Path(row.archive_dir))
        changed += 1
    write_filtered_snapshots(session, data_root)
    return {"rescored": changed}


def write_filtered_snapshots(session: Session, data_root: Path) -> Dict[str, Any]:
    """Writes ONE consolidated operator queue `filtered/shortlist.json` backed by SQL aggregates & active rows."""
    filtered_dir = Path(data_root) / "filtered"
    filtered_dir.mkdir(parents=True, exist_ok=True)
    for stale in (
        "candidate_in_domain.json", "needs_manual_review.json", "ignored_out_of_domain.json",
        "l2_strong_fit.json", "l2_moderate_fit.json", "l2_gap_risk.json",
    ):
        p = filtered_dir / stale
        if p.is_file():
            p.unlink()

    l1_counts: Dict[str, int] = {
        DomainFilterStatus.CANDIDATE_IN_DOMAIN.value: 0,
        DomainFilterStatus.NEEDS_MANUAL_DOMAIN_REVIEW.value: 0,
        DomainFilterStatus.IGNORED_OUT_OF_DOMAIN.value: 0,
    }
    grouped = session.execute(select(TenderRow.l1_status, func.count(TenderRow.id)).group_by(TenderRow.l1_status)).all()
    total_indexed = 0
    for st_val, cnt in grouped:
        c_int = int(cnt or 0)
        total_indexed += c_int
        l1_counts[str(st_val)] = c_int

    active_rows = session.execute(
        select(TenderRow)
        .where(
            (TenderRow.l1_status != DomainFilterStatus.IGNORED_OUT_OF_DOMAIN.value)
            & (TenderRow.lifecycle_status != TenderLifecycleStatus.IGNORED.value)
        )
        .order_by(TenderRow.l1_score.desc(), TenderRow.updated_at.desc())
    ).scalars().all()
    in_domain_items: List[Dict[str, Any]] = []
    needs_review: List[Dict[str, Any]] = []
    for r in active_rows:
        item = _row_to_dict(r)
        if r.l1_status == DomainFilterStatus.NEEDS_MANUAL_DOMAIN_REVIEW.value:
            needs_review.append(item)
        else:
            in_domain_items.append(item)

    payload = {
        "updated_at": _utc_now().isoformat(),
        "summary": {
            "total_indexed": total_indexed,
            **l1_counts,
        },
        "in_domain": in_domain_items,
        "needs_review": needs_review,
    }
    atomic_write_json(filtered_dir / "shortlist.json", payload)
    return payload["summary"]


def record_crawl_run(session: Session, run: CrawlJobRun) -> CrawlRunRow:
    row = CrawlRunRow(**{**run.model_dump(), "status": run.status.value})
    session.merge(row)
    session.flush()
    return row


def record_listings_batch(
    session: Session,
    *,
    portal_id: str,
    tenders_root: Path,
    run_id: str,
    listings: List[ScrapedListing],
    allowed_domains: Set[str],
    evaluator_fn: Callable[[ScrapedListing], DomainFilterVerdict],
    skip_existing: bool = False,
    prune_stale_unpromoted: bool = False,
    sweep_batch_id: Optional[str] = None,
    max_publish_age_days: Optional[int] = None,
) -> Dict[str, Any]:
    """Evaluates L1 relevance, deduplicates, writes disk archives + SQL rows without deleting older sweeps."""
    first_url = listings[0].detail_url if listings else f"https://{portal_id}.local"
    upsert_portal_source(session, PortalSource(portal_id=portal_id, label=portal_id, source_url=first_url, allowed_domains=sorted(allowed_domains)))
    seen_portals: Set[str] = {portal_id}
    recorded: List[Dict[str, Any]] = []
    in_dom = ignored = 0
    sweep_tag = sweep_batch_id or run_id
    today_local = date.today()
    pub_cutoff = (today_local - timedelta(days=int(max_publish_age_days))) if max_publish_age_days is not None else None

    for item in listings:
        item_pid = item.portal_id or portal_id
        if item_pid not in seen_portals:
            upsert_portal_source(session, PortalSource(portal_id=item_pid, label=item_pid, source_url=item.detail_url, allowed_domains=sorted(allowed_domains)))
            seen_portals.add(item_pid)

        # Time-targeted crawl filter: skip listings explicitly published outside target window without deleting prior records
        if pub_cutoff is not None:
            parsed_pub = parse_tender_date(item.published_date)
            if parsed_pub is not None and parsed_pub < pub_cutoff:
                continue

        dk_pre = compute_tender_dedup_key(item_pid, item.tender_ref, item.title, item.detail_url)
        existing_row = session.execute(
            select(TenderRow).where(TenderRow.portal_id == item_pid, TenderRow.dedup_key == dk_pre)
        ).scalar_one_or_none()

        # Respect prior human triage / promoted states on subsequent incremental sweeps
        if existing_row is not None and (
            existing_row.lifecycle_status == TenderLifecycleStatus.PROMOTED.value
            or (existing_row.l1_reason or "").startswith("Human ")
        ):
            existing_row.last_sweep_id = sweep_tag
            if existing_row.l1_status == DomainFilterStatus.IGNORED_OUT_OF_DOMAIN.value:
                ignored += 1
            else:
                in_dom += 1
            recorded.append({
                "dedup_key": existing_row.dedup_key,
                "title": existing_row.title,
                "l1_status": existing_row.l1_status,
                "l1_score": float(getattr(existing_row, "l1_score", 0.0) or 0.0),
                "is_new": False,
            })
            continue

        verdict = evaluator_fn(item)
        row, is_new = upsert_scraped_listing(session, item, domain_verdict=verdict, last_sweep_id=sweep_tag)
        arch_dir = resolve_tender_archive_dir(tenders_root, portal_id=item_pid, reference_date_iso=row.published_at_iso or item.published_date or item.deadline, title=item.title, dedup_key=row.dedup_key)
        arch_json = arch_dir / "tender_record.json"
        rec = (
            TenderArchiveRecord.model_validate_json(arch_json.read_text(encoding="utf-8"))
            if arch_json.is_file()
            else TenderArchiveRecord(
                dedup_key=row.dedup_key, portal_id=item_pid, tender_ref=item.tender_ref, title=item.title,
                organization=item.organization, category=item.category, published_date=item.published_date, deadline=item.deadline, detail_url=item.detail_url,
            )
        )
        old_ddl_iso = _normalize_published_iso(rec.deadline)
        new_ddl_iso = _normalize_published_iso(item.deadline)
        if arch_json.is_file() and old_ddl_iso and new_ddl_iso and old_ddl_iso != new_ddl_iso and verdict.status != DomainFilterStatus.IGNORED_OUT_OF_DOMAIN:
            rec.corrigenda_history.append({
                "detected_at": _utc_now().isoformat(),
                "field": "deadline",
                "previous": str(rec.deadline or old_ddl_iso),
                "current": str(item.deadline or new_ddl_iso),
            })
            if rec.lifecycle_status not in (TenderLifecycleStatus.PROMOTED, TenderLifecycleStatus.IGNORED):
                rec.lifecycle_status = TenderLifecycleStatus.CORRIGENDUM_DETECTED
        rec.title = item.title
        rec.organization = item.organization
        rec.category = item.category
        rec.tender_ref = item.tender_ref or rec.tender_ref
        rec.domain_verdict, rec.deadline, rec.published_date = verdict, item.deadline or rec.deadline, item.published_date or rec.published_date
        if verdict.status == DomainFilterStatus.IGNORED_OUT_OF_DOMAIN:
            rec.lifecycle_status = TenderLifecycleStatus.IGNORED
        elif rec.lifecycle_status == TenderLifecycleStatus.DISCOVERED:
            rec.lifecycle_status = TenderLifecycleStatus.L1_PASSED
        save_tender_archive_atomically(arch_dir, rec)
        sync_archive_record_to_db(session, rec, archive_dir=arch_dir, last_sweep_id=sweep_tag)
        if item.attachment_urls:
            (arch_dir / "attachment_urls.json").write_text(json.dumps(item.attachment_urls, indent=2), encoding="utf-8")
        if verdict.status == DomainFilterStatus.IGNORED_OUT_OF_DOMAIN:
            ignored += 1
        else:
            in_dom += 1
        recorded.append({
            "dedup_key": row.dedup_key,
            "title": item.title,
            "l1_status": verdict.status.value,
            "l1_score": float(verdict.score_hint or 0.0),
            "is_new": is_new,
        })

    if prune_stale_unpromoted and recorded:
        keep_keys = {it["dedup_key"] for it in recorded}
        existing_for_portal = session.execute(select(TenderRow).where(TenderRow.portal_id == portal_id)).scalars().all()
        for old_row in existing_for_portal:
            if (
                old_row.dedup_key not in keep_keys
                and old_row.promoted_rfp_id is None
                and old_row.lifecycle_status != TenderLifecycleStatus.PROMOTED.value
                and not (old_row.l1_reason or "").startswith("Human ")
            ):
                session.delete(old_row)
        session.flush()

    finished = datetime.now(timezone.utc).isoformat()
    record_crawl_run(
        session,
        CrawlJobRun(run_id=run_id, portal_id=portal_id, status=SourceFetchStatus.OK, listings_found=len(recorded), in_domain_count=in_dom, ignored_count=ignored, finished_at=finished),
    )
    write_filtered_snapshots(session, tenders_root)
    append_discovery_log(tenders_root, {"run_id": run_id, "portal_id": portal_id, "status": "ok", "listings_found": len(recorded), "in_domain_count": in_dom, "ignored_count": ignored})
    return {"portal_id": portal_id, "recorded_count": len(recorded), "in_domain_count": in_dom, "ignored_count": ignored, "items": recorded}


def promoted_clause():
    """SQL condition for a tender handed to a bid workspace ("Qualified" in the UI)."""
    return (TenderRow.lifecycle_status == TenderLifecycleStatus.PROMOTED.value) | (
        TenderRow.promoted_rfp_id.is_not(None) & (TenderRow.promoted_rfp_id != "")
    )


def _write_archive_fields(row: TenderRow, **fields: Any) -> None:
    """Mirrors changed fields into the row's `tender_record.json`, the archive the SQL index is rebuilt from."""
    if not row.archive_dir:
        return
    arch_dir = Path(row.archive_dir)
    rec_path = arch_dir / "tender_record.json"
    if not rec_path.is_file():
        return
    rec = TenderArchiveRecord.model_validate_json(rec_path.read_text(encoding="utf-8"))
    for name, value in fields.items():
        setattr(rec, name, value)
    save_tender_archive_atomically(arch_dir, rec)


def release_orphaned_promotions(session: Session, workspaces_dir: Path, tenders_root: Path) -> List[str]:
    """Un-promotes tenders whose bid workspace no longer exists, so "Qualified" matches the bid list.

    Promotion writes `workspaces/<rfp_id>/state.json` before it marks the tender, so a promoted row
    without that file is a stale link (workspace deleted by hand, or its delete failed to unlink).
    Returns the dedup keys released.
    """
    rows = session.execute(select(TenderRow).where(promoted_clause())).scalars().all()
    stale = [r for r in rows if not (r.promoted_rfp_id and (Path(workspaces_dir) / r.promoted_rfp_id / "state.json").is_file())]
    for row in stale:
        ignored = row.l1_status == DomainFilterStatus.IGNORED_OUT_OF_DOMAIN.value
        life = TenderLifecycleStatus.IGNORED if ignored else TenderLifecycleStatus.L1_PASSED
        row.lifecycle_status, row.promoted_rfp_id = life.value, None
        _write_archive_fields(row, lifecycle_status=life, promoted_rfp_id=None)
    if stale:
        session.flush()
        write_filtered_snapshots(session, tenders_root)
    return [r.dedup_key for r in stale]


def _delete_tender_row(session: Session, row: TenderRow, portals_root: Path) -> None:
    """Safely removes local archive files inside `portals_root` and deletes the SQLite row."""
    arch = Path(row.archive_dir) if row.archive_dir else None
    if arch and arch.exists():
        try:
            resolved = arch.resolve()
            if resolved.is_relative_to(portals_root):
                shutil.rmtree(resolved, ignore_errors=True)
        except Exception:
            pass
    session.delete(row)


def update_tenders_triage_status(
    session: Session,
    *,
    tenders_root: Path,
    dedup_keys: List[str],
    action: str,
) -> Dict[str, Any]:
    """Applies human triage overrides (`approve_in_domain`, `dismiss`, `restore`, `delete`) safely to DB + archive."""
    clean_keys = [k.strip().lower() for k in dedup_keys if k.strip()]
    if not clean_keys:
        return {"updated_count": 0, "action": action, "dedup_keys": []}

    rows = session.execute(select(TenderRow).where(TenderRow.dedup_key.in_(clean_keys))).scalars().all()
    if action == "delete":
        portals_root = (Path(tenders_root) / "portals").resolve()
        deleted_keys: List[str] = []
        for row in rows:
            deleted_keys.append(row.dedup_key)
            _delete_tender_row(session, row, portals_root)
        session.flush()
        write_filtered_snapshots(session, tenders_root)
        return {"updated_count": len(deleted_keys), "action": action, "dedup_keys": deleted_keys}

    human_label_map = {
        "approve_in_domain": "Relevant",
        "dismiss": "Irrelevant",
        "restore": "ManualReview",
    }
    updated_keys: List[str] = []
    for row in rows:
        prior_l1_status = str(row.l1_status or "PENDING")
        prior_l1_score = float(getattr(row, "l1_score", 0.0) or 0.0)
        if action == "approve_in_domain":
            new_l1 = DomainFilterStatus.CANDIDATE_IN_DOMAIN
            reason = "Human approved into domain shortlist."
            new_life = TenderLifecycleStatus.PROMOTED if row.lifecycle_status == TenderLifecycleStatus.PROMOTED.value else TenderLifecycleStatus.L1_PASSED
        elif action == "dismiss":
            if row.lifecycle_status == TenderLifecycleStatus.PROMOTED.value:
                continue
            new_l1 = DomainFilterStatus.IGNORED_OUT_OF_DOMAIN
            reason = "Human dismissed from triage queue."
            new_life = TenderLifecycleStatus.IGNORED
        elif action == "restore":
            new_l1 = DomainFilterStatus.NEEDS_MANUAL_DOMAIN_REVIEW
            reason = "Human restored to manual review."
            new_life = TenderLifecycleStatus.PROMOTED if row.lifecycle_status == TenderLifecycleStatus.PROMOTED.value else TenderLifecycleStatus.L1_PASSED
        else:
            raise ValueError(f"Unsupported triage action '{action}'. Use approve_in_domain, dismiss, restore, or delete.")

        record_tender_evaluation(
            session,
            dedup_key=row.dedup_key,
            portal_id=row.portal_id,
            predicted_l1_status=prior_l1_status,
            predicted_l1_score=prior_l1_score,
            human_label=human_label_map[action],
            action=action,
        )
        row.l1_status = new_l1.value
        row.l1_reason = reason
        row.lifecycle_status = new_life.value
        _write_archive_fields(row, domain_verdict=DomainFilterVerdict(status=new_l1, reason=reason), lifecycle_status=new_life)
        updated_keys.append(row.dedup_key)

    session.flush()
    write_filtered_snapshots(session, tenders_root)
    return {"updated_count": len(updated_keys), "action": action, "dedup_keys": updated_keys}


def _retention_candidates(
    session: Session,
    *,
    max_age_days: int = 30,
    now: Optional[datetime] = None,
) -> List[TenderRow]:
    ref_now = now or _utc_now()
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    cutoff = ref_now - timedelta(days=int(max_age_days))
    rows = session.execute(
        select(TenderRow).where(
            TenderRow.promoted_rfp_id.is_(None),
            TenderRow.lifecycle_status != TenderLifecycleStatus.PROMOTED.value,
        )
    ).scalars().all()
    expired: List[TenderRow] = []
    for row in rows:
        created = row.created_at
        if created is None:
            continue
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if created >= cutoff:
            continue
        snooze = row.retention_keep_until
        if snooze is not None:
            if snooze.tzinfo is None:
                snooze = snooze.replace(tzinfo=timezone.utc)
            if snooze > ref_now:
                continue
        expired.append(row)
    return expired


def get_retention_status(
    session: Session,
    *,
    max_age_days: int = 30,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Reports unpromoted sweeps older than `max_age_days` awaiting user delete/snooze permission."""
    candidates = _retention_candidates(session, max_age_days=max_age_days, now=now)
    oldest: Optional[str] = None
    if candidates:
        times = []
        for c in candidates:
            dt = c.created_at
            if dt is not None:
                times.append(dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt)
        if times:
            oldest = min(times).isoformat()
    return {
        "expired_count": len(candidates),
        "cutoff_days": int(max_age_days),
        "oldest_created_at": oldest,
    }


def apply_retention_decision(
    session: Session,
    *,
    tenders_root: Path,
    action: str,
    max_age_days: int = 30,
    snooze_days: int = 30,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Executes user-approved 30-day retention action (`delete` or `keep_another_month`)."""
    ref_now = now or _utc_now()
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    candidates = _retention_candidates(session, max_age_days=max_age_days, now=ref_now)
    clean_action = (action or "").strip().lower()
    if clean_action == "keep_another_month":
        keep_until = ref_now + timedelta(days=int(snooze_days))
        for row in candidates:
            row.retention_keep_until = keep_until
        session.flush()
        return {
            "action": clean_action,
            "affected_count": len(candidates),
            "keep_until": keep_until.isoformat(),
        }
    if clean_action == "delete":
        portals_root = (Path(tenders_root) / "portals").resolve()
        deleted = 0
        for row in candidates:
            _delete_tender_row(session, row, portals_root)
            deleted += 1
        session.flush()
        write_filtered_snapshots(session, tenders_root)
        return {"action": clean_action, "affected_count": deleted, "keep_until": None}
    raise ValueError(f"Unsupported retention action '{action}'. Use delete or keep_another_month.")


def cleanup_discovery_tenders(
    session: Session,
    *,
    tenders_root: Path,
    scope: str,
) -> Dict[str, Any]:
    """Deletes tenders matching a cleanup scope (`expired_deadline`, `out_of_domain`, `expired_and_ignored`, `all_unpromoted`, `all_tenders`)."""
    clean_scope = (scope or "").strip().lower()
    today_iso = date.today().isoformat()
    base_filter = TenderRow.promoted_rfp_id.is_(None) & (TenderRow.lifecycle_status != TenderLifecycleStatus.PROMOTED.value)
    expired_cond = (TenderRow.deadline_iso.is_not(None)) & (TenderRow.deadline_iso != "") & (TenderRow.deadline_iso < today_iso)
    ignored_cond = (
        (TenderRow.l1_status == DomainFilterStatus.IGNORED_OUT_OF_DOMAIN.value)
        | (TenderRow.lifecycle_status == TenderLifecycleStatus.IGNORED.value)
    )

    if clean_scope == "expired_deadline":
        stmt = select(TenderRow).where(base_filter, expired_cond)
    elif clean_scope == "out_of_domain":
        stmt = select(TenderRow).where(base_filter, ignored_cond)
    elif clean_scope == "expired_and_ignored":
        stmt = select(TenderRow).where(base_filter, expired_cond | ignored_cond)
    elif clean_scope == "all_unpromoted":
        stmt = select(TenderRow).where(base_filter)
    elif clean_scope == "all_tenders":
        stmt = select(TenderRow)
    else:
        raise ValueError("Unsupported cleanup scope. Use expired_deadline, out_of_domain, expired_and_ignored, all_unpromoted, or all_tenders.")

    rows = session.execute(stmt).scalars().all()
    portals_root = (Path(tenders_root) / "portals").resolve()
    for row in rows:
        _delete_tender_row(session, row, portals_root)
    session.flush()
    write_filtered_snapshots(session, tenders_root)
    return {"scope": clean_scope, "deleted_count": len(rows)}


def rebuild_sqlite_index_from_archive(session: Session, tenders_root: Path | str) -> int:
    """Rebuilds SQLAlchemy rows cleanly from `engines/discovery/data/portals/**/tender_record.json`."""
    portals_dir = Path(tenders_root) / "portals"
    if not portals_dir.is_dir():
        return 0
    rebuilt = 0
    for json_path in sorted(portals_dir.rglob("tender_record.json")):
        raw = read_json_safe(json_path)
        if not isinstance(raw, dict):
            continue
        record = TenderArchiveRecord.model_validate(raw)
        if session.get(PortalSourceRow, record.portal_id) is None:
            session.add(PortalSourceRow(portal_id=record.portal_id, label=record.portal_id, source_url=record.detail_url))
            session.flush()
        sync_archive_record_to_db(session, record, archive_dir=json_path.parent)
        rebuilt += 1
    return rebuilt


def save_portal_recipe(root_dir: Path | str, recipe: PortalRecipe, *, session: Optional[Session] = None) -> Path:
    """Persists an adaptive CSS recipe to `engines/discovery/data/recipes/<portal_id>.json` and SQLAlchemy."""
    base = Path(root_dir)
    recipe.updated_at = datetime.now(timezone.utc).isoformat()
    stor = _cfg(base).get("storage", {})
    recipes_dir = base / str(stor.get("tenders_dir", "engines/discovery/data")) / str(stor.get("recipes_subdir", "recipes"))
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", recipe.portal_id.strip().lower()).strip("-") or "portal"
    target = recipes_dir / f"{safe_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(target, recipe.model_dump())

    if session is not None:
        row = session.get(PortalRecipeRow, recipe.portal_id) or PortalRecipeRow(portal_id=recipe.portal_id)
        if row not in session:
            session.add(row)
        row.recipe_json = json.dumps(recipe.model_dump())
        row.version = int(recipe.version or 1)
        row.status = str(recipe.status or "approved")
        row.success_count = recipe.success_count
        row.updated_at = recipe.updated_at
        session.flush()
    return target


def load_portal_recipe(root_dir: Path | str, portal_id: str, *, session: Optional[Session] = None) -> Optional[PortalRecipe]:
    """Loads a saved adaptive extraction recipe from disk JSON or SQLAlchemy."""
    base = Path(root_dir)
    stor = _cfg(base).get("storage", {})
    recipes_dir = base / str(stor.get("tenders_dir", "engines/discovery/data")) / str(stor.get("recipes_subdir", "recipes"))
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", portal_id.strip().lower()).strip("-") or "portal"
    raw = read_json_safe(recipes_dir / f"{safe_id}.json")
    if isinstance(raw, dict):
        try:
            return PortalRecipe.model_validate(raw)
        except Exception:
            pass
    if session is not None:
        row = session.get(PortalRecipeRow, portal_id)
        if row is not None:
            try:
                return PortalRecipe.model_validate_json(row.recipe_json)
            except Exception:
                return None
    return None


def _snapshot_to_dict(row: HtmlSnapshotRow) -> Dict[str, Any]:
    return {
        "id": row.id,
        "sha256": row.sha256,
        "portal_id": row.portal_id,
        "crawl_run_id": row.crawl_run_id,
        "source_url": row.source_url,
        "final_url": row.final_url,
        "http_status": int(row.http_status or 0),
        "fetch_method": row.fetch_method,
        "byte_length": int(row.byte_length or 0),
        "gzip_path": row.gzip_path,
        "captured_at": row.captured_at.isoformat() if row.captured_at else None,
    }


def save_html_snapshot(
    session: Session,
    tenders_root: Path | str,
    *,
    portal_id: str,
    crawl_run_id: Optional[str],
    source_url: str,
    final_url: str,
    html: str,
    http_status: int = 200,
    fetch_method: str = "playwright",
) -> HtmlSnapshotRow:
    """Stores a SHA-256 deduplicated gzip-compressed HTML snapshot on disk and registers metadata in SQLite."""
    raw_bytes = (html or "").encode("utf-8", errors="replace")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    safe_portal = re.sub(r"[^a-zA-Z0-9_-]+", "-", (portal_id or "portal").strip().lower()).strip("-") or "portal"
    snap_path = Path(tenders_root) / "snapshots" / safe_portal / f"{digest[:16]}.html.gz"
    if not snap_path.is_file():
        snap_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = snap_path.with_suffix(".gz.tmp")
        with gzip.open(tmp, "wb") as gz:
            gz.write(raw_bytes)
        tmp.replace(snap_path)

    existing = session.execute(select(HtmlSnapshotRow).where(HtmlSnapshotRow.sha256 == digest)).scalar_one_or_none()
    if existing is not None:
        if crawl_run_id and not existing.crawl_run_id:
            existing.crawl_run_id = crawl_run_id
        session.flush()
        return existing

    row = HtmlSnapshotRow(
        sha256=digest,
        portal_id=portal_id,
        crawl_run_id=crawl_run_id,
        source_url=source_url,
        final_url=final_url,
        http_status=int(http_status or 200),
        fetch_method=fetch_method,
        byte_length=len(raw_bytes),
        gzip_path=str(snap_path),
    )
    session.add(row)
    session.flush()
    return row


def read_html_snapshot(row: HtmlSnapshotRow) -> str:
    """Decompresses a stored gzip HTML snapshot safely."""
    path = Path(row.gzip_path)
    if not path.is_file():
        return ""
    with gzip.open(path, "rb") as gz:
        return gz.read().decode("utf-8", errors="replace")


def list_html_snapshots(
    session: Session,
    *,
    portal_id: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Lists stored HTML snapshot metadata ordered most-recent first."""
    stmt = select(HtmlSnapshotRow)
    if portal_id:
        stmt = stmt.where(HtmlSnapshotRow.portal_id == portal_id)
    stmt = stmt.order_by(HtmlSnapshotRow.captured_at.desc(), HtmlSnapshotRow.id.desc()).limit(max(1, min(int(limit), 100)))
    return [_snapshot_to_dict(r) for r in session.execute(stmt).scalars().all()]


def record_tender_evaluation(
    session: Session,
    *,
    dedup_key: str,
    portal_id: str,
    predicted_l1_status: str,
    predicted_l1_score: float,
    human_label: str,
    action: str,
    config_version: str = "settings_v1",
    reviewer: str = "human",
    notes: str = "",
) -> TenderEvaluationRow:
    """Records a human triage decision alongside the original L1 prediction for precision/recall calibration."""
    row = TenderEvaluationRow(
        dedup_key=dedup_key,
        portal_id=portal_id,
        predicted_l1_status=predicted_l1_status,
        predicted_l1_score=float(predicted_l1_score or 0.0),
        human_label=human_label,
        action=action,
        config_version=config_version,
        reviewer=reviewer,
        notes=notes,
    )
    session.add(row)
    session.flush()
    return row


def validate_recipe_against_snapshot(
    session: Session,
    recipe: PortalRecipe,
    *,
    root_dir: Path | str,
) -> Dict[str, Any]:
    """Tests a candidate PortalRecipe cleanly against the archived listing HTML snapshot for that portal."""
    listing_url = (recipe.listing_url or "").strip()
    snap = None
    if listing_url:
        snap = session.execute(
            select(HtmlSnapshotRow)
            .where(
                HtmlSnapshotRow.portal_id == recipe.portal_id,
                (HtmlSnapshotRow.source_url == listing_url) | (HtmlSnapshotRow.final_url == listing_url),
            )
            .order_by(HtmlSnapshotRow.captured_at.desc(), HtmlSnapshotRow.id.desc())
            .limit(1)
        ).scalar_one_or_none()
    if snap is None:
        snap = session.execute(
            select(HtmlSnapshotRow)
            .where(HtmlSnapshotRow.portal_id == recipe.portal_id)
            .order_by(HtmlSnapshotRow.captured_at.desc(), HtmlSnapshotRow.id.desc())
            .limit(1)
        ).scalar_one_or_none()
    if snap is None:
        return {
            "has_snapshot": False,
            "snapshot_sha256": None,
            "extracted_count": 0,
            "sample_titles": [],
            "valid": True,
            "note": "No archived HTML snapshot found yet for portal; staged for review.",
        }
    html = read_html_snapshot(snap)
    if not html.strip():
        return {
            "has_snapshot": True,
            "snapshot_sha256": snap.sha256,
            "extracted_count": 0,
            "sample_titles": [],
            "valid": False,
            "note": "Snapshot file missing or empty on disk.",
        }
    from engines.discovery.agent.extractor import extract_listings_with_recipe

    items = extract_listings_with_recipe(
        html,
        recipe=recipe,
        base_url=snap.final_url or recipe.listing_url,
        dictionaries=load_discovery_dictionaries(root_dir),
    )
    return {
        "has_snapshot": True,
        "snapshot_sha256": snap.sha256,
        "extracted_count": len(items),
        "sample_titles": [it.title[:120] for it in items[:5]],
        "valid": len(items) > 0,
        "note": f"Matched {len(items)} listing(s) against snapshot {snap.sha256[:12]}.",
    }


def create_change_proposal(
    session: Session,
    *,
    root_dir: Path | str,
    recipe: PortalRecipe,
    proposed_by: str = "agent-0",
    notes: str = "",
) -> Dict[str, Any]:
    """Stages a candidate PortalRecipe inside `change_proposals` without modifying production recipes."""
    existing = load_portal_recipe(root_dir, recipe.portal_id, session=session)
    next_version = (int(existing.version) + 1) if existing is not None else max(1, int(recipe.version or 1))
    staged_recipe = recipe.model_copy(update={"version": next_version, "status": "draft", "updated_at": _utc_now().isoformat()})
    validation = validate_recipe_against_snapshot(session, staged_recipe, root_dir=root_dir)

    pid = f"prop-{uuid.uuid4().hex[:10]}"
    row = ChangeProposalRow(
        proposal_id=pid,
        target_type="portal_recipe",
        target_id=recipe.portal_id,
        proposed_by=proposed_by,
        status="pending",
        validation_report_json=json.dumps(validation),
        before_json=json.dumps(existing.model_dump() if existing is not None else {}),
        after_json=json.dumps(staged_recipe.model_dump()),
        notes=notes or recipe.notes or "",
    )
    session.add(row)
    session.flush()
    return {
        "proposal_id": pid,
        "target_type": "portal_recipe",
        "target_id": recipe.portal_id,
        "version": next_version,
        "status": row.status,
        "validation": validation,
    }


def _proposal_to_dict(row: ChangeProposalRow) -> Dict[str, Any]:
    def _load(raw: str) -> Dict[str, Any]:
        try:
            obj = json.loads(raw or "{}")
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    return {
        "proposal_id": row.proposal_id,
        "target_type": row.target_type,
        "target_id": row.target_id,
        "proposed_by": row.proposed_by,
        "status": row.status,
        "validation": _load(row.validation_report_json),
        "before": _load(row.before_json),
        "after": _load(row.after_json),
        "notes": row.notes,
        "approved_by": row.approved_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "applied_at": row.applied_at.isoformat() if row.applied_at else None,
    }


def list_change_proposals(
    session: Session,
    *,
    status: Optional[str] = None,
    target_id: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Lists staged recipe/config governance proposals ordered most-recent first."""
    stmt = select(ChangeProposalRow)
    if status:
        stmt = stmt.where(ChangeProposalRow.status == status)
    if target_id:
        stmt = stmt.where(ChangeProposalRow.target_id == target_id)
    stmt = stmt.order_by(ChangeProposalRow.created_at.desc()).limit(max(1, min(int(limit), 200)))
    return [_proposal_to_dict(r) for r in session.execute(stmt).scalars().all()]


def approve_change_proposal(
    session: Session,
    *,
    root_dir: Path | str,
    proposal_id: str,
    approved_by: str = "human",
) -> Dict[str, Any]:
    """Approves a pending PortalRecipe proposal after checking snapshot validation and base-version freshness."""
    row = session.get(ChangeProposalRow, proposal_id)
    if row is None:
        raise KeyError(f"Proposal '{proposal_id}' not found.")
    if row.status != "pending":
        raise ValueError(f"Proposal '{proposal_id}' is already '{row.status}'.")

    validation = json.loads(row.validation_report_json or "{}")
    if validation.get("has_snapshot") and not validation.get("valid", True):
        raise ValueError(
            f"Proposal '{proposal_id}' failed snapshot validation (matched 0 listings). "
            "Reject or update selectors before approval."
        )

    if row.target_type == "portal_recipe":
        before_data = json.loads(row.before_json or "{}")
        current = load_portal_recipe(root_dir, row.target_id, session=session)
        if current is not None:
            expected_ver = int(before_data.get("version") or 0) if before_data else 0
            if not before_data or int(current.version or 1) != expected_ver:
                raise ValueError(
                    f"Stale proposal '{proposal_id}': active recipe for '{row.target_id}' is now v{current.version}, "
                    f"whereas proposal was staged from {'no baseline' if not before_data else f'v{expected_ver}'}."
                )
        staged = PortalRecipe.model_validate_json(row.after_json)
        next_ver = (int(current.version) + 1) if current is not None else max(1, int(staged.version or 1))
        approved_recipe = staged.model_copy(update={"version": next_ver, "status": "approved"})
        save_portal_recipe(root_dir, approved_recipe, session=session)
    row.status = "approved"
    row.approved_by = approved_by
    row.applied_at = _utc_now()
    session.flush()
    return _proposal_to_dict(row)


def reject_change_proposal(
    session: Session,
    *,
    proposal_id: str,
    approved_by: str = "human",
    notes: str = "",
) -> Dict[str, Any]:
    """Rejects a pending governance proposal without altering live production recipes."""
    row = session.get(ChangeProposalRow, proposal_id)
    if row is None:
        raise KeyError(f"Proposal '{proposal_id}' not found.")
    if row.status != "pending":
        raise ValueError(f"Proposal '{proposal_id}' is already '{row.status}'.")
    row.status = "rejected"
    row.approved_by = approved_by
    if notes:
        row.notes = f"{row.notes}\nRejected: {notes}".strip()
    row.applied_at = _utc_now()
    session.flush()
    return _proposal_to_dict(row)


def compute_operational_metrics(session: Session) -> Dict[str, Any]:
    """Computes unified Module 1 crawl health, snapshot coverage, and human-vs-L1 calibration metrics."""
    runs = session.execute(select(CrawlRunRow)).scalars().all()
    evals = session.execute(select(TenderEvaluationRow)).scalars().all()
    snap_count = int(session.execute(select(func.count(HtmlSnapshotRow.id))).scalar() or 0)
    total_tenders = int(session.execute(select(func.count(TenderRow.id))).scalar() or 0)
    pending_proposals = int(
        session.execute(select(func.count(ChangeProposalRow.proposal_id)).where(ChangeProposalRow.status == "pending")).scalar() or 0
    )

    total_runs = len(runs)
    ok_runs = sum(1 for r in runs if r.status == "ok")
    total_evals = len(evals)
    agreed = sum(
        1
        for e in evals
        if (e.human_label == "Relevant" and e.predicted_l1_status == "CANDIDATE_IN_DOMAIN")
        or (e.human_label == "Irrelevant" and e.predicted_l1_status == "IGNORED_OUT_OF_DOMAIN")
    )
    return {
        "crawl_runs_total": total_runs,
        "crawl_runs_ok": ok_runs,
        "crawl_success_rate": round(ok_runs / total_runs, 3) if total_runs else 0.0,
        "total_tenders_indexed": total_tenders,
        "html_snapshots_count": snap_count,
        "pending_proposals_count": pending_proposals,
        "human_evaluations_count": total_evals,
        "l1_human_agreement_rate": round(agreed / total_evals, 3) if total_evals else None,
    }


def list_tender_evaluations(
    session: Session,
    *,
    portal_id: Optional[str] = None,
    dedup_key: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Lists human-vs-L1 triage calibration logs ordered most-recent first."""
    stmt = select(TenderEvaluationRow)
    if portal_id:
        stmt = stmt.where(TenderEvaluationRow.portal_id == portal_id)
    if dedup_key:
        stmt = stmt.where(TenderEvaluationRow.dedup_key == dedup_key)
    stmt = stmt.order_by(TenderEvaluationRow.created_at.desc()).limit(max(1, min(int(limit), 200)))
    return [
        {
            "id": e.id,
            "dedup_key": e.dedup_key,
            "portal_id": e.portal_id,
            "predicted_l1_status": e.predicted_l1_status,
            "predicted_l1_score": float(e.predicted_l1_score or 0.0),
            "human_label": e.human_label,
            "action": e.action,
            "config_version": e.config_version,
            "reviewer": e.reviewer,
            "notes": e.notes,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in session.execute(stmt).scalars().all()
    ]


def rollback_change_proposal(
    session: Session,
    *,
    root_dir: Path | str,
    proposal_id: str,
    rolled_back_by: str = "operator",
    notes: str = "",
) -> Dict[str, Any]:
    """Rolls back an approved PortalRecipe change to its previous recipe snapshot with version increment."""
    row = session.get(ChangeProposalRow, proposal_id)
    if row is None:
        raise KeyError(f"Proposal '{proposal_id}' not found.")
    if row.status != "approved":
        raise ValueError(f"Only approved proposals can be rolled back (current status='{row.status}').")
    if row.target_type == "portal_recipe":
        before_data = json.loads(row.before_json or "{}")
        if not before_data:
            raise ValueError(f"Proposal '{proposal_id}' has no prior recipe snapshot to restore.")
        prior = PortalRecipe.model_validate(before_data)
        current = load_portal_recipe(root_dir, row.target_id, session=session)
        next_ver = (int(current.version) + 1) if current is not None else int(prior.version) + 1
        restored = prior.model_copy(update={"version": next_ver, "status": "approved", "notes": f"Rolled back {proposal_id}"})
        save_portal_recipe(root_dir, restored, session=session)
    row.status = "rolled_back"
    row.approved_by = rolled_back_by
    if notes:
        row.notes = f"{row.notes}\nRolled back: {notes}".strip()
    row.applied_at = _utc_now()
    session.flush()
    return _proposal_to_dict(row)


def replay_snapshot_extraction(
    session: Session,
    *,
    root_dir: Path | str,
    portal_id: str,
    row_selector: Optional[str] = None,
    link_selector: Optional[str] = None,
    max_snapshots: int = 5,
) -> Dict[str, Any]:
    """Shadow-replays extraction & $0 L1 filtering on stored HTML snapshots with zero network calls or DB mutations."""
    snaps = session.execute(
        select(HtmlSnapshotRow)
        .where(HtmlSnapshotRow.portal_id == portal_id)
        .order_by(HtmlSnapshotRow.captured_at.desc(), HtmlSnapshotRow.id.desc())
        .limit(max(1, min(int(max_snapshots), 20)))
    ).scalars().all()
    if not snaps:
        return {"portal_id": portal_id, "snapshots_replayed": 0, "listings_found": 0, "in_domain_count": 0, "runs": []}

    from engines.discovery.agent.extractor import extract_listings_from_html, extract_listings_with_recipe
    from engines.discovery.core.filters import evaluate_domain_relevance

    dicts = load_discovery_dictionaries(root_dir)
    saved_recipe = load_portal_recipe(root_dir, portal_id, session=session)
    override_recipe = (
        PortalRecipe(
            portal_id=portal_id,
            listing_url=snaps[0].final_url,
            row_selector=row_selector.strip(),
            link_selector=(link_selector or "a[href]").strip(),
        )
        if row_selector and row_selector.strip()
        else None
    )

    total_found = total_in_dom = 0
    runs: List[Dict[str, Any]] = []
    for snap in snaps:
        html = read_html_snapshot(snap)
        if not html.strip():
            continue
        active_recipe = override_recipe or saved_recipe
        if active_recipe is not None:
            items = extract_listings_with_recipe(html, recipe=active_recipe, base_url=snap.final_url, dictionaries=dicts)
        else:
            items = extract_listings_from_html(html, portal_id=portal_id, base_url=snap.final_url, dictionaries=dicts)
        in_dom = 0
        sample_titles: List[str] = []
        for it in items:
            v = evaluate_domain_relevance(it, dictionaries=dicts)
            if v.status != DomainFilterStatus.IGNORED_OUT_OF_DOMAIN:
                in_dom += 1
                if len(sample_titles) < 5:
                    sample_titles.append(it.title[:120])
        total_found += len(items)
        total_in_dom += in_dom
        runs.append({
            "snapshot_id": snap.id,
            "sha256": snap.sha256[:12],
            "url": snap.final_url,
            "listings_found": len(items),
            "in_domain_count": in_dom,
            "sample_titles": sample_titles,
        })
    return {
        "portal_id": portal_id,
        "snapshots_replayed": len(runs),
        "listings_found": total_found,
        "in_domain_count": total_in_dom,
        "runs": runs,
    }


def sync_company_capabilities_registry(session: Session, root_dir: Path | str) -> List[Dict[str, Any]]:
    """Syncs company capability domains, registrations and data gaps from the company knowledge engine."""
    from engines.knowledge import KnowledgeNotBuilt, current_knowledge

    entries: List[Dict[str, Any]] = []
    try:
        knowledge = current_knowledge()
    except KnowledgeNotBuilt:
        knowledge = None
    if knowledge is not None:
        view = knowledge.view("internal")
        for record in (r for r in knowledge.records if view.sees(r)):
            data = record.data
            if record.section == "capabilities.domains":
                entries.append({
                    "capability_id": f"cap-domain-{record.key}"[:120], "category": "domain",
                    "title": str(data.get("name") or record.key)[:240], "status": "verified", "approved": 1,
                    "source_ref": f"company_pack#{record.pointer}",
                    "notes": ", ".join(str(t) for t in (data.get("technologies") or [])[:6])[:500],
                })
            elif record.section == "registrations":
                active = data.get("status") == "active"
                entries.append({
                    "capability_id": f"cap-reg-{record.key}"[:120], "category": "certification",
                    "title": f"{data.get('kind', '')}: {data.get('authority', '')} ({record.key})"[:240],
                    "status": "verified" if active else "yellow_gap", "approved": 1 if active else 0,
                    "source_ref": f"company_pack#{record.pointer}",
                    "notes": f"Status: {data.get('status')} | Expiry: {data.get('expiry_date') or 'not recorded'}"[:500],
                })
        gaps = [i for i in knowledge.health.get("issues") or [] if i["severity"] in ("critical", "warning")]
        for n, issue in enumerate(gaps, start=1):
            entries.append({
                "capability_id": f"cap-gap-{n:03d}", "category": "supplementary_gap",
                "title": view.scrub_text(issue["message"])[:240], "status": "yellow_gap", "approved": 0,
                "source_ref": f"company_pack#{issue['pointer']}", "notes": f"Data health ({issue['severity']})",
            })

    entries.append({
        "capability_id": "cap-excl-restricted-defense",
        "category": "exclusion",
        "title": "Restricted Defense / Anonymized NDA Engagements",
        "status": "excluded",
        "approved": 1,
        "source_ref": "company knowledge privacy (restricted records)",
        "notes": "Keep anonymized capability summary only unless NDA/clearance applies.",
    })

    for item in entries:
        row = session.get(CompanyCapabilityRow, item["capability_id"])
        if row is None:
            row = CompanyCapabilityRow(capability_id=item["capability_id"], version=1, **{k: v for k, v in item.items() if k != "capability_id"})
            session.add(row)
        else:
            changed = (row.title != item["title"] or row.status != item["status"] or row.notes != item["notes"])
            row.category = item["category"]
            row.title = item["title"]
            row.status = item["status"]
            row.approved = item["approved"]
            row.source_ref = item["source_ref"]
            row.notes = item["notes"]
            if changed:
                row.version = int(row.version or 1) + 1
    session.flush()
    return list_company_capabilities(session)


def list_company_capabilities(
    session: Session,
    *,
    category: Optional[str] = None,
    status: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Lists versioned company capabilities, gaps, and explicit exclusions from SQLite."""
    stmt = select(CompanyCapabilityRow)
    if category:
        stmt = stmt.where(CompanyCapabilityRow.category == category)
    if status:
        stmt = stmt.where(CompanyCapabilityRow.status == status)
    stmt = stmt.order_by(CompanyCapabilityRow.category.asc(), CompanyCapabilityRow.capability_id.asc())
    return [
        {
            "capability_id": r.capability_id,
            "category": r.category,
            "title": r.title,
            "status": r.status,
            "version": int(r.version or 1),
            "approved": bool(r.approved),
            "source_ref": r.source_ref,
            "notes": r.notes,
        }
        for r in session.execute(stmt).scalars().all()
    ]
