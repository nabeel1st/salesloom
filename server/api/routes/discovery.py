"""Procurement Discovery, Portal Registry, Web Search & Gate 1 Promotion Router (/api/discovery)."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from engines.discovery.agent.fetcher import validate_external_url
from engines.discovery.agent.scout import DiscoveryScoutAgent, DiscoveryToolRuntime
from engines.discovery.core.auth import (
    load_session_metadata,
    resolve_portal_credentials,
    save_user_assisted_session,
)
from engines.discovery.core.filters import L1_MATCH_MODERATE, L1_MATCH_STRONG, parse_tender_date
from engines.discovery.core.handoff import planned_rfp_id, promote_and_qualify
from engines.discovery.core.repository import (
    AttachmentRow,
    CrawlRunRow,
    HtmlSnapshotRow,
    PortalSourceRow,
    TenderRow,
    add_portal_source,
    apply_retention_decision,
    approve_change_proposal,
    cleanup_discovery_tenders,
    compute_operational_metrics,
    discovery_database_url,
    get_retention_status,
    init_discovery_database,
    list_change_proposals,
    list_html_snapshots,
    load_discovery_settings,
    load_portal_sources,
    promoted_clause,
    read_html_snapshot,
    reject_change_proposal,
    release_orphaned_promotions,
    remove_portal_source,
    resolve_discovery_data_dir,
    rollback_change_proposal,
    set_portal_enabled,
    update_tenders_triage_status,
)
from engines.discovery.core.schemas import AuthMode, PortalSource
from server.api.deps import ROOT_DIR, verify_internal_token
from server.core.database import session_scope
from server.llm.groq_client import resolve_groq_model

router = APIRouter(
    prefix="/api/discovery",
    tags=["discovery"],
    dependencies=[Depends(verify_internal_token)],
)

_PORTAL_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{1,63}$")
_DEDUP_KEY_RE = re.compile(r"^[a-fA-F0-9]{16,128}$")

_JOB_LOCK = threading.Lock()
_DB_READY: set[str] = set()


def _blank_job() -> Dict[str, Any]:
    return {
        "job_id": None,
        "status": "idle",
        "stop_requested": False,
        "started_at": None,
        "finished_at": None,
        "progress": {},
        "result": None,
        "error": None,
    }


_JOBS: Dict[str, Dict[str, Any]] = {
    "crawl": _blank_job(),
    "promote": {**_blank_job(), "dedup_key": None, "auto_batch": False},
}
_CANCEL_EVENTS: Dict[str, threading.Event] = {
    "crawl": threading.Event(),
    "promote": threading.Event(),
}


class CreatePortalSourceRequest(BaseModel):
    portal_id: str = Field(..., min_length=2, max_length=64)
    label: str = Field(..., min_length=2, max_length=160)
    source_url: str = Field(..., min_length=8, max_length=500)
    province: str = Field(default="Federal", max_length=80)
    fetch_method: str = Field(default="playwright", pattern="^(playwright|httpx)$")
    auth_mode: AuthMode = AuthMode.PUBLIC
    portal_category: str = Field(default="public", pattern="^(public|private)$")
    max_pages: Optional[int] = Field(default=None, ge=1, le=50)
    enabled: bool = True
    allowed_domains: List[str] = Field(default_factory=list)


class ProposalActionRequest(BaseModel):
    notes: str = ""
    approved_by: str = "operator"


class UserSessionRequest(BaseModel):
    cookies: List[Dict[str, Any]] = Field(default_factory=list)
    storage_state: Optional[Dict[str, Any]] = None


class TogglePortalRequest(BaseModel):
    enabled: bool


class CrawlRequest(BaseModel):
    portal_ids: Optional[List[str]] = None
    province: Optional[str] = None
    focus_keywords: Optional[List[str]] = None
    download_in_domain: bool = False
    skip_existing: bool = True
    ignore_expiry: Optional[bool] = None
    time_window: Optional[str] = Field(default="all", pattern="^(today|week|month|all)$")
    background: bool = True


class TriageActionRequest(BaseModel):
    dedup_keys: List[str] = Field(..., min_length=1)
    action: str = Field(..., pattern="^(approve_in_domain|dismiss|restore|delete)$")


class CleanupTendersRequest(BaseModel):
    scope: str = Field(..., pattern="^(expired_deadline|out_of_domain|expired_and_ignored|all_unpromoted|all_tenders)$")


class SearchTendersRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=300)
    site_filters: Optional[List[str]] = None
    max_results: int = Field(default=10, ge=1, le=25)


class PreflightRequest(BaseModel):
    dedup_keys: Optional[List[str]] = None
    limit: int = Field(default=5, ge=1, le=25)
    download_if_missing: bool = False


class PromoteRequest(BaseModel):
    dedup_key: Optional[str] = None
    auto_batch: bool = False
    limit: Optional[int] = Field(default=None, ge=1, le=25)
    rfp_id: Optional[str] = None
    download_if_missing: bool = True
    force_rerun: bool = False
    dry_run: bool = False
    background: bool = True


class RetentionDecisionRequest(BaseModel):
    action: str = Field(..., pattern="^(delete|keep_another_month)$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _discovery_db_url() -> str:
    db_url = discovery_database_url(ROOT_DIR)
    if db_url not in _DB_READY:
        init_discovery_database(ROOT_DIR, database_url=db_url)
        _DB_READY.add(db_url)
    return db_url


def _validate_portal_id(raw_id: str) -> str:
    clean = (raw_id or "").strip().lower()
    if not _PORTAL_ID_RE.match(clean):
        raise HTTPException(
            status_code=400,
            detail="Portal ID must be 2-64 chars (letters, digits, '-' or '_').",
        )
    return clean


def _validate_dedup_key(raw_key: str) -> str:
    clean = (raw_key or "").strip().lower()
    if not _DEDUP_KEY_RE.match(clean):
        raise HTTPException(status_code=400, detail="Invalid tender dedup_key format.")
    return clean


def _clean_tender_title(raw: Optional[str]) -> str:
    text = re.sub(r"\s+", " ", raw or "").strip()
    cleaned = re.sub(r"^(?:[>»•|]+|\-\s+)+", "", text).strip()
    return cleaned or text or "Untitled Solicitation"


def _read_promoted_workspace_summary(promoted_rfp_id: Optional[str]) -> Dict[str, Any]:
    empty = {
        "qualification_decision": None,
        "workspace_stage": None,
        "has_gate1_report": False,
        "qualification_green_count": None,
        "qualification_yellow_count": None,
        "qualification_red_count": None,
        "qualification_total_count": None,
    }
    if not promoted_rfp_id:
        return empty
    ws_dir = ROOT_DIR / "workspaces" / promoted_rfp_id
    state_file = ws_dir / "state.json"
    if not state_file.is_file():
        return empty
    try:
        raw = json.loads(state_file.read_text(encoding="utf-8"))
        q_counts = {"g": None, "y": None, "r": None, "t": None}
        qual_file = ws_dir / "artifacts" / "01_qualification.json"
        if qual_file.is_file():
            try:
                q_raw = json.loads(qual_file.read_text(encoding="utf-8"))
                reqs = q_raw.get("requirements") or []
                if isinstance(reqs, list) and reqs:
                    q_counts["t"] = len(reqs)
                    q_counts["g"] = sum(1 for item in reqs if str(item.get("status") or "").upper() == "GREEN")
                    q_counts["y"] = sum(1 for item in reqs if str(item.get("status") or "").upper() == "YELLOW")
                    q_counts["r"] = sum(1 for item in reqs if str(item.get("status") or "").upper() == "RED")
            except Exception:
                pass
        return {
            "qualification_decision": raw.get("qualification_decision"),
            "workspace_stage": raw.get("current_stage"),
            "has_gate1_report": (ws_dir / "artifacts" / "01_overview_and_gaps.md").is_file(),
            "qualification_green_count": q_counts["g"],
            "qualification_yellow_count": q_counts["y"],
            "qualification_red_count": q_counts["r"],
            "qualification_total_count": q_counts["t"],
        }
    except Exception:
        return empty


_ARCHIVE_URL_RE = re.compile(r"/202[0-4]/|/(?:2020|2021|2022|2023|2024)[-_.]")
_ARCHIVE_TITLE_RE = re.compile(r"^\s*(?:ber\s*[-:]|evaluation\s+report\b|cancelled\b)", re.I)


def _is_historical_archive_row(row: TenderRow) -> bool:
    url = str(row.detail_url or "")
    title = str(row.title or "")
    pub = str(row.published_date or "")
    if _ARCHIVE_URL_RE.search(url):
        return True
    if not row.deadline and (
        re.search(r"\b202[0-4]\b", pub)
        or _ARCHIVE_TITLE_RE.search(title)
    ):
        return True
    return False


def _resolve_upload_info(row: TenderRow) -> tuple[Optional[str], str, datetime]:
    """Returns (iso_date_or_timestamp, upload_source, sortable_utc_datetime) for reliable sorting & display."""
    pub_iso = (row.published_at_iso or "").strip()
    if not pub_iso and row.published_date:
        parsed = parse_tender_date(row.published_date)
        if parsed is not None:
            pub_iso = parsed.isoformat()

    created = row.created_at or row.updated_at or datetime.now(timezone.utc)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)

    if pub_iso:
        try:
            d = date.fromisoformat(pub_iso[:10])
            # Preserve exact portal upload date while using discovery time as same-day tie-breaker
            sort_dt = datetime(d.year, d.month, d.day, created.hour, created.minute, created.second, tzinfo=timezone.utc)
            return pub_iso[:10], "portal", sort_dt
        except ValueError:
            pass
    return created.isoformat(), "discovered", created


def _parse_json_list_safe(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [str(x) for x in parsed if str(x).strip()] if isinstance(parsed, list) else []
    except Exception:
        return []


def _derive_filename_from_url(url: str) -> str:
    """Derives an exact, human-readable document name from a remote portal attachment URL."""
    from engines.discovery.agent.fetcher import filename_from_url

    return filename_from_url(url) or "tender_document.pdf"


def _serialize_tender(row: TenderRow) -> Dict[str, Any]:
    downloaded_items = [
        {
            "version": a.version,
            "filename": a.filename,
            "sha256": a.sha256,
            "size_bytes": a.size_bytes,
            "source_url": a.source_url,
            "downloaded": True,
        }
        for a in sorted(row.attachments or [], key=lambda item: item.version)
    ]
    seen_urls = {str(item.get("source_url") or "").strip() for item in downloaded_items if item.get("source_url")}
    attachments = list(downloaded_items)

    # Reflect un-downloaded remote portal links with exact filenames (lazy download happens seamlessly on Qualify)
    if row.archive_dir:
        hints_path = Path(row.archive_dir) / "attachment_urls.json"
        if hints_path.is_file():
            try:
                raw_urls = json.loads(hints_path.read_text(encoding="utf-8"))
                if isinstance(raw_urls, list):
                    for raw_u in raw_urls:
                        u = str(raw_u or "").strip()
                        if not u or u in seen_urls:
                            continue
                        seen_urls.add(u)
                        attachments.append(
                            {
                                "version": 0,
                                "filename": _derive_filename_from_url(u),
                                "sha256": "",
                                "size_bytes": 0,
                                "source_url": u,
                                "downloaded": False,
                            }
                        )
            except Exception:
                pass
    ws_meta = _read_promoted_workspace_summary(row.promoted_rfp_id)
    upload_date, upload_source, _ = _resolve_upload_info(row)
    parsed_ddl = parse_tender_date(row.deadline)
    deadline_iso = getattr(row, "deadline_iso", None) or (parsed_ddl.isoformat() if parsed_ddl else None)
    days_until = (parsed_ddl - date.today()).days if parsed_ddl is not None else None
    return {
        "portal_id": row.portal_id,
        "dedup_key": row.dedup_key,
        "tender_ref": row.tender_ref,
        "title": _clean_tender_title(row.title),
        "organization": row.organization,
        "category": row.category,
        "published_date": row.published_date,
        "upload_date": upload_date,
        "upload_source": upload_source,
        "deadline": row.deadline,
        "deadline_iso": deadline_iso,
        "days_until_deadline": days_until,
        "detail_url": row.detail_url,
        "l1_status": row.l1_status,
        "l1_score": float(getattr(row, "l1_score", 0.0) or 0.0),
        "l1_matched_terms": _parse_json_list_safe(getattr(row, "l1_matched_terms_json", "[]")),
        "l1_reason": row.l1_reason,
        "l1_signals": _parse_json_obj_safe(getattr(row, "l1_signals_json", "{}")),
        "lifecycle_status": row.lifecycle_status,
        "promoted_rfp_id": row.promoted_rfp_id,
        "last_sweep_id": row.last_sweep_id,
        "is_historical_archive": _is_historical_archive_row(row),
        "qualification_decision": ws_meta["qualification_decision"],
        "workspace_stage": ws_meta["workspace_stage"],
        "has_gate1_report": ws_meta["has_gate1_report"],
        "qualification_green_count": ws_meta["qualification_green_count"],
        "qualification_yellow_count": ws_meta["qualification_yellow_count"],
        "qualification_red_count": ws_meta["qualification_red_count"],
        "qualification_total_count": ws_meta["qualification_total_count"],
        "attachments": attachments,
        "attachment_count": len(attachments),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _serialize_crawl_run(row: CrawlRunRow) -> Dict[str, Any]:
    return {
        "run_id": row.run_id,
        "portal_id": row.portal_id,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "status": row.status,
        "fetch_method_used": row.fetch_method_used,
        "listings_found": row.listings_found,
        "in_domain_count": row.in_domain_count,
        "ignored_count": row.ignored_count,
        "error_message": row.error_message,
    }


def _snapshot_jobs() -> Dict[str, Any]:
    with _JOB_LOCK:
        return {
            "crawl_job": {**_JOBS["crawl"], "progress": dict(_JOBS["crawl"].get("progress") or {})},
            "promote_job": {**_JOBS["promote"], "progress": dict(_JOBS["promote"].get("progress") or {})},
        }


def _update_progress(job_key: str, data: Dict[str, Any], *, expected_job_id: Optional[str] = None) -> None:
    with _JOB_LOCK:
        if expected_job_id is not None and _JOBS[job_key].get("job_id") != expected_job_id:
            return
        if _JOBS[job_key].get("status") != "running":
            return
        _JOBS[job_key]["progress"] = {**(_JOBS[job_key].get("progress") or {}), **data}


def _matches_bucket(row: TenderRow, bucket: str) -> bool:
    b = (bucket or "shortlist").strip().lower()
    is_ignored = row.l1_status == "IGNORED_OUT_OF_DOMAIN" or row.lifecycle_status == "IGNORED"
    is_promoted = row.lifecycle_status == "PROMOTED" or bool(row.promoted_rfp_id)
    score = float(getattr(row, "l1_score", 0.0) or 0.0)
    if b == "all":
        return True
    if b == "shortlist":
        return not is_ignored
    if b == "strong_fit":
        return not is_ignored and score >= L1_MATCH_STRONG
    if b == "moderate_fit":
        return not is_ignored and L1_MATCH_MODERATE <= score < L1_MATCH_STRONG
    if b == "low_fit":
        return not is_ignored and score < L1_MATCH_MODERATE
    if b == "in_domain":
        return row.l1_status == "CANDIDATE_IN_DOMAIN"
    if b in ("manual_review", "needs_review"):
        return row.l1_status == "NEEDS_MANUAL_DOMAIN_REVIEW"
    if b == "promoted":
        return is_promoted
    if b == "ignored":
        return is_ignored
    if b in ("archives", "duplicates"):
        return True
    return not is_ignored


def _dedup_key_norm(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()[:90]


def _filter_by_timeframe(rows: List[TenderRow], timeframe: str) -> List[TenderRow]:
    tf = (timeframe or "all").strip().lower()
    if tf == "all" or not rows:
        return rows
    if tf == "latest_sweep":
        swept = [r for r in rows if r.last_sweep_id]
        if swept:
            latest_row = max(swept, key=lambda r: (r.updated_at or r.created_at or datetime.min.replace(tzinfo=timezone.utc)))
            target_sid = latest_row.last_sweep_id
            return [r for r in rows if r.last_sweep_id == target_sid]
        # Legacy fallback before first tagged sweep: rows touched on latest crawl date
        dates = [((r.updated_at or r.created_at).date()) for r in rows if (r.updated_at or r.created_at)]
        if not dates:
            return rows
        latest_day = max(dates)
        return [r for r in rows if (r.updated_at or r.created_at) and (r.updated_at or r.created_at).date() == latest_day]

    today_ref = date.today()
    cutoff = today_ref if tf == "today" else (today_ref - timedelta(days=7))
    out: List[TenderRow] = []
    for r in rows:
        _, _, sort_dt = _resolve_upload_info(r)
        if sort_dt.date() >= cutoff:
            out.append(r)
    return out


def _sort_tender_rows(rows: List[TenderRow], sort_by: str, sort_order: Optional[str] = None) -> List[TenderRow]:
    key_mode = (sort_by or "newest").strip().lower()
    default_ord = "desc" if key_mode in ("newest", "fit") else "asc"
    ord_dir = (sort_order or default_ord).strip().lower()
    is_desc = ord_dir == "desc"

    if key_mode == "fit":
        return sorted(
            rows,
            key=lambda r: (
                float(getattr(r, "l1_score", 0.0) or 0.0),
                _resolve_upload_info(r)[2].timestamp(),
            ),
            reverse=is_desc,
        )
    if key_mode == "title":
        return sorted(rows, key=lambda r: _clean_tender_title(r.title).lower(), reverse=is_desc)
    if key_mode == "deadline":
        dated = [r for r in rows if parse_tender_date(r.deadline) is not None]
        undated = [r for r in rows if parse_tender_date(r.deadline) is None]
        dated_sorted = sorted(
            dated,
            key=lambda r: (parse_tender_date(r.deadline).isoformat(), _resolve_upload_info(r)[2].timestamp()),
            reverse=is_desc,
        )
        undated_sorted = sorted(undated, key=lambda r: _resolve_upload_info(r)[2].timestamp(), reverse=True)
        return dated_sorted + undated_sorted
    # Default: newest uploaded
    return sorted(
        rows,
        key=lambda r: (
            _resolve_upload_info(r)[2].timestamp(),
            float(getattr(r, "l1_score", 0.0) or 0.0),
        ),
        reverse=is_desc,
    )


def _parse_json_obj_safe(raw: Optional[str]) -> Dict[str, Any]:
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _compute_summary(
    session,
    portal_id: Optional[str] = None,
    *,
    include_archives: bool = False,
    dedup_titles: bool = True,
    timeframe: str = "all",
    sort_by: str = "newest",
    sort_order: Optional[str] = None,
    need_ignored: bool = False,
) -> tuple[Dict[str, int], List[TenderRow], List[TenderRow], List[TenderRow], List[TenderRow]]:
    tf_norm = (timeframe or "all").strip().lower()
    # "Qualified" counts bid workspaces: drop promotions whose workspace is gone before counting.
    release_orphaned_promotions(session, ROOT_DIR / "workspaces", resolve_discovery_data_dir(ROOT_DIR))
    total_count_stmt = select(func.count(TenderRow.id))
    ignored_count_stmt = select(func.count(TenderRow.id)).where(
        (TenderRow.l1_status == "IGNORED_OUT_OF_DOMAIN") | (TenderRow.lifecycle_status == "IGNORED")
    )
    promoted_count_stmt = select(func.count(TenderRow.id)).where(promoted_clause())
    att_stmt = select(func.count(func.distinct(AttachmentRow.tender_id)))
    if portal_id:
        total_count_stmt = total_count_stmt.where(TenderRow.portal_id == portal_id)
        ignored_count_stmt = ignored_count_stmt.where(TenderRow.portal_id == portal_id)
        promoted_count_stmt = promoted_count_stmt.where(TenderRow.portal_id == portal_id)
        att_stmt = att_stmt.join(TenderRow, TenderRow.id == AttachmentRow.tender_id).where(TenderRow.portal_id == portal_id)

    total_indexed = int(session.execute(total_count_stmt).scalar() or 0)
    with_atts = int(session.execute(att_stmt).scalar() or 0)

    if tf_norm == "all" and not need_ignored:
        # Fast SQL path: load ONLY non-ignored shortlist rows (~50) while computing ignored/promoted totals in SQL
        ignored = int(session.execute(ignored_count_stmt).scalar() or 0)
        promoted_cnt = int(session.execute(promoted_count_stmt).scalar() or 0)
        active_stmt = select(TenderRow).where(
            (TenderRow.l1_status != "IGNORED_OUT_OF_DOMAIN") & (TenderRow.lifecycle_status != "IGNORED")
        )
        if portal_id:
            active_stmt = active_stmt.where(TenderRow.portal_id == portal_id)
        active_raw = session.execute(active_stmt).scalars().all()
        active_all = _sort_tender_rows(active_raw, sort_by, sort_order)
        scoped_rows = active_all
    else:
        stmt = select(TenderRow)
        if portal_id:
            stmt = stmt.where(TenderRow.portal_id == portal_id)
        all_portal_rows = session.execute(stmt).scalars().all()
        scoped_rows = _sort_tender_rows(_filter_by_timeframe(all_portal_rows, timeframe), sort_by, sort_order)
        ignored = sum(1 for r in scoped_rows if r.l1_status == "IGNORED_OUT_OF_DOMAIN" or r.lifecycle_status == "IGNORED")
        active_all = [r for r in scoped_rows if r.l1_status != "IGNORED_OUT_OF_DOMAIN" and r.lifecycle_status != "IGNORED"]
        promoted_cnt = sum(
            1 for r in scoped_rows if r.lifecycle_status == "PROMOTED" or bool(r.promoted_rfp_id)
        )

    active_view: List[TenderRow] = []
    archive_rows: List[TenderRow] = []
    duplicate_rows: List[TenderRow] = []
    seen_titles: set[str] = set()
    for r in active_all:
        if not include_archives and _is_historical_archive_row(r):
            archive_rows.append(r)
            continue
        if dedup_titles:
            tkey = _dedup_key_norm(r.title or "")
            if tkey and tkey in seen_titles:
                duplicate_rows.append(r)
                continue
            if tkey:
                seen_titles.add(tkey)
        active_view.append(r)

    in_domain = sum(1 for r in active_view if r.l1_status == "CANDIDATE_IN_DOMAIN")
    needs_review = sum(1 for r in active_view if r.l1_status == "NEEDS_MANUAL_DOMAIN_REVIEW")
    strong_fit = sum(1 for r in active_view if float(getattr(r, "l1_score", 0.0) or 0.0) >= L1_MATCH_STRONG)
    moderate_fit = sum(1 for r in active_view if L1_MATCH_MODERATE <= float(getattr(r, "l1_score", 0.0) or 0.0) < L1_MATCH_STRONG)
    low_fit = sum(1 for r in active_view if float(getattr(r, "l1_score", 0.0) or 0.0) < L1_MATCH_MODERATE)

    summary = {
        "total_indexed": total_indexed,
        "shortlist": in_domain + needs_review,
        "in_domain": in_domain,
        "strong_fit": strong_fit,
        "moderate_fit": moderate_fit,
        "low_fit": low_fit,
        "needs_review": needs_review,
        "ignored": ignored,
        "archives_hidden": len(archive_rows),
        "duplicates_hidden": len(duplicate_rows),
        "promoted": promoted_cnt,
        "with_attachments": with_atts,
    }
    return summary, scoped_rows, active_view, archive_rows, duplicate_rows


@router.get("/overview")
def get_discovery_overview(
    bucket: str = Query(default="shortlist"),
    l1_status: Optional[str] = Query(default=None),
    portal_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    timeframe: str = Query(default="all", pattern="^(all|latest_sweep|today|week)$"),
    sort: str = Query(default="newest", pattern="^(newest|deadline|fit|title)$"),
    order: Optional[str] = Query(default=None, pattern="^(asc|desc)$"),
    include_archives: bool = Query(default=False),
    dedup_titles: bool = Query(default=True),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict:
    """Returns consistent SQL triage counts, server-paginated sorted tenders, portal catalog, and retention status."""
    cfg = load_discovery_settings(ROOT_DIR)
    handoff_cfg = cfg.get("handoff") or {}
    retention_cfg = cfg.get("retention") or {}
    stage2_model = resolve_groq_model(ROOT_DIR, role="gate1_qualifier", fallback="qwen/qwen3.6-27b")
    sources = load_portal_sources(ROOT_DIR, only_enabled=False, resolve_dns=False)
    provinces = sorted({s.province for s in sources if s.province})
    db_url = _discovery_db_url()

    b_norm = (bucket or "shortlist").strip().lower()
    want_ignored = b_norm in ("ignored", "all") or (l1_status == "IGNORED_OUT_OF_DOMAIN")
    with session_scope(ROOT_DIR, database_url=db_url) as session:
        summary, scoped_rows, active_view, archive_rows, duplicate_rows = _compute_summary(
            session,
            portal_id=portal_id,
            include_archives=include_archives,
            dedup_titles=dedup_titles,
            timeframe=timeframe,
            sort_by=sort,
            sort_order=order,
            need_ignored=want_ignored,
        )
        retention_alert = get_retention_status(
            session,
            max_age_days=int(retention_cfg.get("max_age_days", 30)),
        )

        # Single-source-of-truth row pool so ledger counts ALWAYS match paginated total_filtered
        if b_norm == "archives" and not l1_status:
            candidate_rows = archive_rows
        elif b_norm == "duplicates" and not l1_status:
            candidate_rows = duplicate_rows
        elif b_norm in ("ignored", "promoted", "all") and not l1_status:
            candidate_rows = scoped_rows
        else:
            candidate_rows = active_view

        q_text = (search or "").strip().lower()
        matching: List[TenderRow] = []
        for row in candidate_rows:
            if l1_status:
                if row.l1_status != l1_status:
                    continue
            elif not _matches_bucket(row, b_norm):
                continue

            if q_text:
                haystack = " ".join([
                    row.title or "",
                    row.organization or "",
                    row.tender_ref or "",
                    row.portal_id or "",
                    row.category or "",
                    row.l1_reason or "",
                ]).lower()
                if q_text not in haystack:
                    continue
            matching.append(row)

        total_filtered = len(matching)
        page_slice = matching[offset : offset + limit]
        page_ids = [r.id for r in page_slice]
        if page_ids:
            hydrated = {
                r.id: r
                for r in session.execute(
                    select(TenderRow).options(selectinload(TenderRow.attachments)).where(TenderRow.id.in_(page_ids))
                ).scalars().all()
            }
            filtered = [_serialize_tender(hydrated.get(r.id, r)) for r in page_slice]
        else:
            filtered = []

        source_rows = {
            sr.portal_id: sr
            for sr in session.execute(select(PortalSourceRow)).scalars().all()
        }
        recent_runs = [
            _serialize_crawl_run(cr)
            for cr in session.execute(
                select(CrawlRunRow).order_by(CrawlRunRow.started_at.desc()).limit(15)
            ).scalars().all()
        ]

    enriched_sources = []
    for src in sources:
        sr = source_rows.get(src.portal_id)
        enriched_sources.append(
            {
                **src.model_dump(),
                "last_status": sr.last_status if sr else "never",
                "last_error": sr.last_error if sr else "",
                "last_checked_at": sr.last_crawled_at.isoformat() if (sr and sr.last_crawled_at) else None,
            }
        )

    jobs = _snapshot_jobs()
    return {
        "summary": summary,
        "retention_alert": retention_alert,
        "total_filtered": total_filtered,
        "offset": offset,
        "limit": limit,
        "bucket": bucket,
        "tenders": filtered,
        "sources": enriched_sources,
        "provinces": provinces,
        "recent_runs": recent_runs,
        "settings": {
            "max_auto_qualify_per_run": int(handoff_cfg.get("max_auto_qualify_per_run", 5)),
            "require_local_attachment": bool(handoff_cfg.get("require_local_attachment", True)),
            "retention_days": int(retention_cfg.get("max_age_days", 30)),
            "qualifier_model": stage2_model,
        },
        **jobs,
    }


@router.post("/sources", status_code=201)
def create_or_update_source(body: CreatePortalSourceRequest) -> dict:
    clean_id = _validate_portal_id(body.portal_id)
    try:
        safe_url = validate_external_url(body.source_url, resolve_dns=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    src = PortalSource(
        portal_id=clean_id,
        label=body.label.strip(),
        province=body.province.strip() or "Federal",
        source_url=safe_url,
        fetch_method=body.fetch_method,
        auth_mode=body.auth_mode,
        portal_category=body.portal_category,
        max_pages=body.max_pages,
        enabled=body.enabled,
        allowed_domains=[d.strip().lower() for d in body.allowed_domains if d.strip()],
    )
    db_url = _discovery_db_url()
    with session_scope(ROOT_DIR, database_url=db_url) as session:
        add_portal_source(ROOT_DIR, src, session=session, resolve_dns=False)
    return {"status": "saved", "source": src.model_dump()}


@router.patch("/sources/{portal_id}/toggle")
def toggle_source(portal_id: str, body: TogglePortalRequest) -> dict:
    clean_id = _validate_portal_id(portal_id)
    db_url = _discovery_db_url()
    try:
        with session_scope(ROOT_DIR, database_url=db_url) as session:
            updated = set_portal_enabled(ROOT_DIR, clean_id, body.enabled, session=session)
        return {"status": "updated", "source": updated.model_dump()}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/sources/{portal_id}")
def delete_source(portal_id: str) -> dict:
    clean_id = _validate_portal_id(portal_id)
    db_url = _discovery_db_url()
    with session_scope(ROOT_DIR, database_url=db_url) as session:
        removed = remove_portal_source(ROOT_DIR, clean_id, session=session)
    if not removed:
        raise HTTPException(status_code=404, detail=f"Portal '{clean_id}' not found.")
    return {"status": "removed", "portal_id": clean_id}


@router.get("/sources/{portal_id}/auth-status")
def get_portal_auth_status(portal_id: str) -> dict:
    """Returns strictly non-secret authentication & session metadata for a configured portal."""
    clean_id = _validate_portal_id(portal_id)
    sources = {s.portal_id: s for s in load_portal_sources(ROOT_DIR, include_seed_file=True, only_enabled=False, resolve_dns=False)}
    src = sources.get(clean_id)
    if src is None:
        raise HTTPException(status_code=404, detail=f"Portal '{clean_id}' not found.")
    creds = resolve_portal_credentials(ROOT_DIR, src.portal_id, credential_ref=src.credential_ref)
    meta = load_session_metadata(ROOT_DIR, src.portal_id)
    return {
        "portal_id": src.portal_id,
        "auth_mode": src.auth_mode.value,
        "portal_category": src.portal_category,
        "has_credentials": bool(creds),
        "session_status": "public" if src.auth_mode == AuthMode.PUBLIC else str(meta.get("status") or "missing"),
        "has_active_session": bool(meta.get("status") == "active" and meta.get("has_storage_state")),
        "authenticated_at": meta.get("authenticated_at"),
        "last_error": meta.get("last_error") or "",
    }


@router.post("/sources/{portal_id}/session")
def upload_portal_user_session(portal_id: str, body: UserSessionRequest) -> dict:
    """Stores an authorized user-assisted session (post CAPTCHA/MFA verification) without returning cookie secrets."""
    clean_id = _validate_portal_id(portal_id)
    sources = {s.portal_id: s for s in load_portal_sources(ROOT_DIR, include_seed_file=True, only_enabled=False, resolve_dns=False)}
    src = sources.get(clean_id)
    if src is None:
        raise HTTPException(status_code=404, detail=f"Portal '{clean_id}' not found.")
    try:
        saved = save_user_assisted_session(
            ROOT_DIR,
            src,
            cookies=body.cookies,
            storage_state=body.storage_state,
        )
        return {
            "status": "saved",
            "portal_id": saved["portal_id"],
            "session_status": saved["status"],
            "cookie_count": saved["cookie_count"],
            "authenticated_at": saved["authenticated_at"],
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/crawl")
def trigger_portal_crawl(body: CrawlRequest):
    all_sources = load_portal_sources(ROOT_DIR, only_enabled=False, resolve_dns=False)
    if body.portal_ids:
        wanted = {_validate_portal_id(pid) for pid in body.portal_ids}
        selected = [s for s in all_sources if s.portal_id in wanted]
    elif body.province:
        prov_low = body.province.strip().lower()
        selected = [s for s in all_sources if s.enabled and s.province.strip().lower() == prov_low]
    else:
        selected = [s for s in all_sources if s.enabled]

    if not selected:
        raise HTTPException(status_code=400, detail="No matching enabled procurement portals found.")

    clean_focus = [k.strip() for k in (body.focus_keywords or []) if k.strip()]
    if not body.background:
        report = DiscoveryScoutAgent(ROOT_DIR).run_all_portals(
            sources=selected,
            download_in_domain=body.download_in_domain,
            focus_keywords=clean_focus or None,
            skip_existing=body.skip_existing,
            ignore_expiry=body.ignore_expiry,
            time_window=body.time_window,
        )
        return {"status": report.get("status", "completed"), "report": report}

    with _JOB_LOCK:
        if _JOBS["crawl"]["status"] == "running":
            return JSONResponse(status_code=202, content={"status": "running", "crawl_job": _snapshot_jobs()["crawl_job"]})
        job_id = f"crawl-{uuid.uuid4().hex[:8]}"
        cancel_ev = threading.Event()
        _CANCEL_EVENTS["crawl"] = cancel_ev
        _JOBS["crawl"].update(
            {
                "job_id": job_id,
                "status": "running",
                "stop_requested": False,
                "started_at": _utc_now_iso(),
                "finished_at": None,
                "progress": {"portals_total": len(selected), "portals_done": 0, "current_portal": "", "listings_found": 0, "in_domain_count": 0, "downloaded_count": 0},
                "result": None,
                "error": None,
            }
        )

    def _run_bg() -> None:
        try:
            report = DiscoveryScoutAgent(ROOT_DIR).run_all_portals(
                sources=selected,
                download_in_domain=body.download_in_domain,
                focus_keywords=clean_focus or None,
                skip_existing=body.skip_existing,
                ignore_expiry=body.ignore_expiry,
                time_window=body.time_window,
                cancel_event=cancel_ev,
                progress_cb=lambda p: _update_progress("crawl", p, expected_job_id=job_id),
            )
            final_status = "stopped" if cancel_ev.is_set() or report.get("status") == "stopped" else "completed"
            with _JOB_LOCK:
                if _JOBS["crawl"].get("job_id") == job_id:
                    _JOBS["crawl"].update({"status": final_status, "finished_at": _utc_now_iso(), "result": report, "error": None})
        except Exception as exc:
            with _JOB_LOCK:
                if _JOBS["crawl"].get("job_id") == job_id:
                    _JOBS["crawl"].update({"status": "failed", "finished_at": _utc_now_iso(), "error": str(exc)})

    threading.Thread(target=_run_bg, daemon=True).start()
    return JSONResponse(status_code=202, content={"status": "running", "crawl_job": _snapshot_jobs()["crawl_job"]})


@router.patch("/tenders/triage")
def batch_triage_tenders(body: TriageActionRequest) -> dict:
    clean_keys = [_validate_dedup_key(k) for k in body.dedup_keys]
    db_url = _discovery_db_url()
    tenders_root = resolve_discovery_data_dir(ROOT_DIR)
    try:
        with session_scope(ROOT_DIR, database_url=db_url) as session:
            return update_tenders_triage_status(
                session,
                tenders_root=tenders_root,
                dedup_keys=clean_keys,
                action=body.action,
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/retention")
def handle_discovery_retention(body: RetentionDecisionRequest) -> dict:
    """Deletes or snoozes unpromoted sweeps older than the configured retention window."""
    cfg = load_discovery_settings(ROOT_DIR)
    retention_cfg = cfg.get("retention") or {}
    db_url = _discovery_db_url()
    tenders_root = resolve_discovery_data_dir(ROOT_DIR)
    with session_scope(ROOT_DIR, database_url=db_url) as session:
        res = apply_retention_decision(
            session,
            tenders_root=tenders_root,
            action=body.action,
            max_age_days=int(retention_cfg.get("max_age_days", 30)),
            snooze_days=int(retention_cfg.get("snooze_days", 30)),
        )
        alert = get_retention_status(
            session,
            max_age_days=int(retention_cfg.get("max_age_days", 30)),
        )
    return {**res, "retention_alert": alert}


@router.post("/cleanup")
def cleanup_tenders_endpoint(body: CleanupTendersRequest) -> dict:
    """Deletes unpromoted expired-deadline and/or out-of-domain tenders cleanly."""
    db_url = _discovery_db_url()
    tenders_root = resolve_discovery_data_dir(ROOT_DIR)
    try:
        with session_scope(ROOT_DIR, database_url=db_url) as session:
            return cleanup_discovery_tenders(session, tenders_root=tenders_root, scope=body.scope)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/governance")
def get_discovery_governance(limit: int = Query(default=25, ge=1, le=100)) -> dict:
    """Returns crawl reliability metrics, archived HTML snapshots, and pending recipe proposals."""
    db_url = _discovery_db_url()
    with session_scope(ROOT_DIR, database_url=db_url) as session:
        metrics = compute_operational_metrics(session)
        snapshots = list_html_snapshots(session, limit=limit)
        proposals = list_change_proposals(session, limit=limit)
    return {"metrics": metrics, "snapshots": snapshots, "proposals": proposals}


@router.get("/snapshots/{snapshot_id}")
def preview_html_snapshot(snapshot_id: int, max_chars: int = Query(default=6000, ge=500, le=20000)) -> dict:
    """Returns snapshot metadata plus a bounded HTML excerpt from local gzip storage."""
    db_url = _discovery_db_url()
    with session_scope(ROOT_DIR, database_url=db_url) as session:
        snap = session.get(HtmlSnapshotRow, snapshot_id)
        if snap is None:
            raise HTTPException(status_code=404, detail=f"Snapshot '{snapshot_id}' not found.")
        html = read_html_snapshot(snap)
        return {
            "id": snap.id,
            "sha256": snap.sha256,
            "portal_id": snap.portal_id,
            "crawl_run_id": snap.crawl_run_id,
            "final_url": snap.final_url,
            "http_status": snap.http_status,
            "fetch_method": snap.fetch_method,
            "byte_length": snap.byte_length,
            "captured_at": snap.captured_at.isoformat() if snap.captured_at else None,
            "excerpt": html[:max_chars],
            "truncated": len(html) > max_chars,
        }


@router.post("/proposals/{proposal_id}/approve")
def approve_discovery_proposal(proposal_id: str, body: Optional[ProposalActionRequest] = None) -> dict:
    """Human-in-the-loop approval promoting a staged PortalRecipe into production."""
    db_url = _discovery_db_url()
    try:
        with session_scope(ROOT_DIR, database_url=db_url) as session:
            proposal = approve_change_proposal(
                session,
                root_dir=ROOT_DIR,
                proposal_id=proposal_id,
                approved_by=(body.approved_by if body else "operator"),
            )
        return {"status": "approved", "proposal": proposal}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/proposals/{proposal_id}/reject")
def reject_discovery_proposal(proposal_id: str, body: Optional[ProposalActionRequest] = None) -> dict:
    """Rejects a staged recipe proposal cleanly without altering active recipes."""
    db_url = _discovery_db_url()
    try:
        with session_scope(ROOT_DIR, database_url=db_url) as session:
            proposal = reject_change_proposal(
                session,
                proposal_id=proposal_id,
                approved_by=(body.approved_by if body else "operator"),
                notes=(body.notes if body else ""),
            )
        return {"status": "rejected", "proposal": proposal}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/proposals/{proposal_id}/rollback")
def rollback_discovery_proposal(proposal_id: str, body: Optional[ProposalActionRequest] = None) -> dict:
    """Rolls back an approved PortalRecipe proposal to its preserved previous version cleanly."""
    db_url = _discovery_db_url()
    try:
        with session_scope(ROOT_DIR, database_url=db_url) as session:
            proposal = rollback_change_proposal(
                session,
                root_dir=ROOT_DIR,
                proposal_id=proposal_id,
                rolled_back_by=(body.approved_by if body else "operator"),
                notes=(body.notes if body else ""),
            )
        return {"status": "rolled_back", "proposal": proposal}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/jobs/{job_type}/stop")
def stop_discovery_job(job_type: str) -> dict:
    clean = job_type.strip().lower()
    if clean not in _JOBS:
        raise HTTPException(status_code=404, detail=f"Unknown discovery job '{job_type}'.")
    active_job_id: Optional[str] = None
    with _JOB_LOCK:
        _CANCEL_EVENTS[clean].set()
        if _JOBS[clean]["status"] == "running":
            _JOBS[clean]["stop_requested"] = True
            active_job_id = _JOBS[clean].get("job_id")
        current = dict(_JOBS[clean])

    # Ensure UI never hangs in "Stopping..." if an in-flight native C++/network call takes >1.5s to unwind
    if active_job_id:
        def _force_mark_stopped() -> None:
            with _JOB_LOCK:
                if _JOBS[clean].get("job_id") == active_job_id and _JOBS[clean].get("status") == "running":
                    _JOBS[clean].update(
                        {
                            "job_id": None,
                            "status": "stopped",
                            "stop_requested": True,
                            "finished_at": _utc_now_iso(),
                            "result": {"status": "stopped", "reason": "Stopped cleanly by operator."},
                            "error": None,
                        }
                    )

        timer = threading.Timer(1.5, _force_mark_stopped)
        timer.daemon = True
        timer.start()

    return {"status": "stop_requested", "job_type": clean, "job": current}


@router.get("/crawl-status")
def get_crawl_status() -> dict:
    db_url = _discovery_db_url()
    with session_scope(ROOT_DIR, database_url=db_url) as session:
        summary, _, _, _, _ = _compute_summary(session)
        recent_runs = [
            _serialize_crawl_run(cr)
            for cr in session.execute(
                select(CrawlRunRow).order_by(CrawlRunRow.started_at.desc()).limit(10)
            ).scalars().all()
        ]
    return {**_snapshot_jobs(), "summary": summary, "recent_runs": recent_runs}


@router.get("/stream")
async def stream_discovery_status():
    """Streams live discovery job progress, portal states, and DB summary counts over SSE."""
    db_url = _discovery_db_url()

    async def _gen():
        for _ in range(900):  # bounded 9-minute stream safety ceiling
            jobs = _snapshot_jobs()
            with session_scope(ROOT_DIR, database_url=db_url) as session:
                summary, _, _, _, _ = _compute_summary(session)
            payload = {**jobs, "summary": summary, "server_time": _utc_now_iso()}
            yield f"event: status\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            any_active = any(jobs[k].get("status") == "running" for k in ("crawl_job", "promote_job"))
            if not any_active:
                break
            await asyncio.sleep(0.65)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/search")
def search_tenders_web(body: SearchTendersRequest) -> dict:
    try:
        return DiscoveryToolRuntime(ROOT_DIR).tool_web_search_tenders(
            query=body.query.strip(),
            site_filters=body.site_filters,
            max_results=body.max_results,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Web search failed: {exc}") from exc


@router.post("/tenders/{dedup_key}/download")
def download_tender_attachments(dedup_key: str) -> dict:
    clean_key = _validate_dedup_key(dedup_key)
    res = DiscoveryToolRuntime(ROOT_DIR).tool_download_tender_files(dedup_key=clean_key)
    if res.get("error") and "not found" in str(res["error"]).lower():
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@router.get("/tenders/{dedup_key}/files/{version}")
def get_tender_file(dedup_key: str, version: int):
    """A downloaded tender document, sent as a file download (the browser saves it under its own name)."""
    from fastapi.responses import FileResponse

    clean_key = _validate_dedup_key(dedup_key)
    with session_scope(ROOT_DIR, database_url=_discovery_db_url()) as session:
        row = session.execute(select(TenderRow).options(selectinload(TenderRow.attachments))
                              .where(TenderRow.dedup_key == clean_key)).scalar_one_or_none()
        att = next((a for a in (row.attachments if row else []) if a.version == version), None)
        if row is None or att is None or not row.archive_dir:
            raise HTTPException(status_code=404, detail="That document is not downloaded for this tender.")
        archive = Path(row.archive_dir).resolve()
        path = (archive / (att.relative_path or f"files/{att.filename}")).resolve()
        filename = att.filename
    if archive not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="That document is no longer on disk; use Fetch Files again.")
    return FileResponse(path, filename=filename)


@router.post("/preflight")
def preflight_discovery_cost(body: PreflightRequest) -> dict:
    """Zero-LLM cost preflight auditing digital vs. scanned/VLM pages before human approval."""
    import yaml
    from engines.qualifier.core.doc_reader import (classify_pdf_pages, compute_file_sha256, make_doc_id, reading_settings,
                                                   stage1_config_sig)

    q_cfg_path = ROOT_DIR / "engines" / "qualifier" / "config" / "settings.yaml"
    q_cfg = yaml.safe_load(q_cfg_path.read_text(encoding="utf-8")) if q_cfg_path.is_file() else {}
    vision_cfg = reading_settings(ROOT_DIR)
    max_vlm_pages = 0  # no cap: every page Qwen must read is read (one page per call)
    cfg_sig = stage1_config_sig(vision_cfg)
    cache_root = ROOT_DIR / str(((q_cfg or {}).get("doc_reader") or {}).get("cache_dir") or "engines/qualifier/data/.cache")

    db_url = _discovery_db_url()
    targets: List[TenderRow] = []
    with session_scope(ROOT_DIR, database_url=db_url) as session:
        if body.dedup_keys:
            clean_keys = [_validate_dedup_key(k) for k in body.dedup_keys[:25]]
            targets = list(
                session.execute(
                    select(TenderRow).options(selectinload(TenderRow.attachments)).where(TenderRow.dedup_key.in_(clean_keys))
                ).scalars().all()
            )
        else:
            candidates = list(
                session.execute(
                    select(TenderRow)
                    .options(selectinload(TenderRow.attachments))
                    .where(
                        TenderRow.l1_status == "CANDIDATE_IN_DOMAIN",
                        TenderRow.promoted_rfp_id.is_(None),
                    )
                    .order_by(TenderRow.l1_score.desc(), TenderRow.updated_at.desc())
                ).scalars().all()
            )
            for c in candidates:
                if not _is_historical_archive_row(c):
                    targets.append(c)
                if len(targets) >= int(body.limit or 5):
                    break

    total_pages = digital_pages = vlm_pages = vlm_requests = cached_count = 0
    items: List[Dict[str, Any]] = []
    rt = DiscoveryToolRuntime(ROOT_DIR) if body.download_if_missing else None

    def _resolve_local_paths(t_row: TenderRow) -> List[Path]:
        paths: List[Path] = []
        arch_raw = str(t_row.archive_dir or "").strip()
        arch_dir = (Path(arch_raw) if Path(arch_raw).is_absolute() else (ROOT_DIR / arch_raw)) if arch_raw else None
        for att in t_row.attachments or []:
            rel = str(att.relative_path or "").strip()
            if not rel:
                continue
            for cand in (
                (arch_dir / rel) if arch_dir else None,
                (arch_dir / "files" / att.filename) if arch_dir else None,
                ROOT_DIR / rel,
                Path(rel),
            ):
                if cand is not None and cand.is_file():
                    paths.append(cand)
                    break
        return paths

    for row in targets:
        local_paths = _resolve_local_paths(row)
        if not local_paths and rt is not None:
            rt.tool_download_tender_files(dedup_key=row.dedup_key)
            with session_scope(ROOT_DIR, database_url=db_url) as s2:
                fresh = s2.execute(
                    select(TenderRow).options(selectinload(TenderRow.attachments)).where(TenderRow.dedup_key == row.dedup_key)
                ).scalar_one_or_none()
                if fresh:
                    local_paths = _resolve_local_paths(fresh)

        t_pages = d_pages = s_pages = reqs = 0
        is_cached = False
        for lp in local_paths:
            if lp.suffix.lower() != ".pdf":
                continue
            sha = compute_file_sha256(lp)
            doc_id = make_doc_id(lp, sha)
            bundle = cache_root / doc_id / "stage1_bundle.json"
            if bundle.is_file():
                try:
                    if json.loads(bundle.read_text(encoding="utf-8")).get("config_sig") == cfg_sig:
                        is_cached = True
                except Exception:
                    pass
            triage = classify_pdf_pages(lp, vision_cfg, int(vision_cfg.get("scan_workers") or 1))
            t_pages += len(triage)
            flagged_n = sum(1 for t in triage if t.route != "code")  # pages Qwen reviews or transcribes
            d_pages += len(triage) - flagged_n
            if not is_cached:
                s_pages += flagged_n
                reqs += flagged_n  # one page per call

        if is_cached:
            cached_count += 1
        total_pages += t_pages
        digital_pages += d_pages
        vlm_pages += s_pages
        vlm_requests += reqs
        items.append(
            {
                "dedup_key": row.dedup_key,
                "title": _clean_tender_title(row.title),
                "portal_id": row.portal_id,
                "is_historical_archive": _is_historical_archive_row(row),
                "has_local_files": bool(local_paths),
                "total_pages": t_pages,
                "digital_pages": d_pages,
                "vlm_pages": s_pages,
                "vlm_requests": reqs,
                "cached": is_cached,
            }
        )

    est_usd = round((vlm_requests * 0.004) + (len(items) * 0.005), 3)
    return {
        "tender_count": len(items),
        "total_pages": total_pages,
        "digital_pages": digital_pages,
        "vlm_pages": vlm_pages,
        "vlm_requests": vlm_requests,
        "cached_tenders": cached_count,
        "max_vlm_pages_per_pdf": max_vlm_pages,
        "estimated_usd": est_usd,
        "items": items,
    }


@router.post("/promote")
def promote_discovered_tender(body: PromoteRequest):
    if not body.dedup_key and not body.auto_batch:
        raise HTTPException(status_code=400, detail="Provide dedup_key or auto_batch=true.")

    clean_key = _validate_dedup_key(body.dedup_key) if body.dedup_key else None
    if body.dry_run or not body.background:
        try:
            return promote_and_qualify(
                ROOT_DIR,
                dedup_key=clean_key,
                auto_batch=body.auto_batch,
                limit=body.limit,
                rfp_id=body.rfp_id,
                download_if_missing=body.download_if_missing,
                force_rerun=body.force_rerun,
                dry_run=body.dry_run,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    with _JOB_LOCK:
        if _JOBS["promote"]["status"] == "running":
            return JSONResponse(status_code=202, content={"status": "running", "promote_job": _snapshot_jobs()["promote_job"]})
        job_id = f"promote-{uuid.uuid4().hex[:8]}"
        cancel_ev = threading.Event()
        _CANCEL_EVENTS["promote"] = cancel_ev
        # the bid this job qualifies, known up front: the UI opens its qualification page and shows the progress there
        planned_rfp = planned_rfp_id(ROOT_DIR, clean_key, body.rfp_id) if clean_key else None
        initial_title = "Top fit candidates"
        if clean_key:
            try:
                with session_scope(ROOT_DIR, database_url=_discovery_db_url()) as s_init:
                    t_init = s_init.execute(select(TenderRow).where(TenderRow.dedup_key == clean_key)).scalar_one_or_none()
                    if t_init and t_init.title:
                        initial_title = _clean_tender_title(t_init.title)
            except Exception:
                initial_title = "Selected tender"
        _JOBS["promote"].update(
            {
                "job_id": job_id,
                "status": "running",
                "stop_requested": False,
                "dedup_key": clean_key,
                "rfp_id": planned_rfp,
                "auto_batch": body.auto_batch,
                "started_at": _utc_now_iso(),
                "finished_at": None,
                "progress": {
                    "items_done": 0,
                    "items_total": 1 if clean_key else int(body.limit or 5),
                    "step_index": 1,
                    "steps_total": 4,
                    "progress_pct": 5,
                    "current_title": initial_title,
                    "current_step": "Fetching tender documents...",
                    "rfp_id": planned_rfp,
                },
                "result": None,
                "error": None,
            }
        )

    def _run_promote_bg() -> None:
        try:
            result = promote_and_qualify(
                ROOT_DIR,
                dedup_key=clean_key,
                auto_batch=body.auto_batch,
                limit=body.limit,
                rfp_id=body.rfp_id,
                download_if_missing=body.download_if_missing,
                force_rerun=body.force_rerun,
                dry_run=False,
                cancel_event=cancel_ev,
                progress_cb=lambda p: _update_progress("promote", p, expected_job_id=job_id),
            )
            final_status = "stopped" if cancel_ev.is_set() or result.get("status") == "stopped" else "completed"
            with _JOB_LOCK:
                if _JOBS["promote"].get("job_id") == job_id:
                    _JOBS["promote"].update({"status": final_status, "finished_at": _utc_now_iso(), "result": result, "error": None})
        except Exception as exc:
            with _JOB_LOCK:
                if _JOBS["promote"].get("job_id") == job_id:
                    _JOBS["promote"].update({"status": "failed", "finished_at": _utc_now_iso(), "error": str(exc)})

    threading.Thread(target=_run_promote_bg, daemon=True).start()
    return JSONResponse(status_code=202, content={"status": "running", "promote_job": _snapshot_jobs()["promote_job"]})
