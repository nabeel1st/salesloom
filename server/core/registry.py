"""Shared workspace discovery, secure multi-file ingestion, async intake trigger, and notification store."""

from __future__ import annotations

import logging
import shutil
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.api.deps import (
    ALLOWED_RFP_EXTENSIONS,
    MAX_RFP_PDF_PAGES,
    MAX_RFP_UPLOAD_BYTES,
    stream_upload_to_path,
)
from server.core.pipeline import BidPipeline
from server.core.schemas import (
    WorkspaceState,
    describe_workspace_file,
    normalize_pipeline_stage,
)
from server.core.state import StateManager
from server.shared.io import atomic_write_json, read_json_safe
from server.shared.paths import (
    ensure_runtime_data_dir,
    has_allowed_extension,
    is_safe_subpath,
    sanitize_filename,
    validate_rfp_slug,
    validate_uploaded_file_bytes,
)

logger = logging.getLogger(__name__)
_NOTIFY_LOCK = threading.Lock()
_INTAKE_LOCK = threading.Lock()
_ACTIVE_INTAKE_THREADS: Dict[str, threading.Thread] = {}


def classify_workspace_file(rel_path: str) -> Dict[str, str]:
    lower = rel_path.lower()
    name = Path(rel_path).name
    if lower.endswith(".docx"):
        return {"kind": "doc", "agent": "proposal-engine", "title": f"Export: {name}"}
    if "00_parsed" in lower or lower.startswith("input/"):
        return {"kind": "doc", "agent": "ingestion", "title": name}
    if "01_overview" in lower or "01_qualification" in lower or "01_go_no_go" in lower or "01_requirements" in lower or "01_management" in lower:
        return {"kind": "requirements", "agent": "rfp-qualifier", "title": name}
    if "02_compliance_matrix" in lower or "03_proposal_plan" in lower:
        return {"kind": "architecture", "agent": "proposal-engine", "title": name}
    if "04_checks" in lower:
        return {"kind": "review", "agent": "proposal-engine", "title": name}
    return {"kind": "other", "agent": "system", "title": name}


def _extract_bid_security_short(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text or text.lower().startswith(("not specified", "n/a", "none")):
        return ""
    import re
    pct_match = re.search(r"\b\d+(?:\.\d+)?\s*%", text)
    amt_match = re.search(
        r"\b(?:PKR|Rs\.?|USD|\$)\s*[\d,]+(?:\.\d+)?(?:\s*(?:million|billion|M|B|K))?",
        text,
        re.IGNORECASE,
    )
    parts: List[str] = []
    if pct_match:
        parts.append(pct_match.group(0).replace(" ", ""))
    if amt_match:
        parts.append(amt_match.group(0).strip())
    if parts:
        suffix = " (CDR)" if "cdr" in text.lower() and len(parts) == 1 else ""
        return " · ".join(parts) + suffix
    short = re.split(r"\s+(?:in favor|to be|payable|as)\b|[;,]", text, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    return (short[:32] + "…") if len(short) > 32 else short


def _extract_bid_type_short(
    qual_raw: Dict[str, Any],
    snapshot: Dict[str, Any],
    disc_meta: Dict[str, Any],
    source_filename: Any = None,
) -> str:
    import re
    hay = " ".join(
        str(v or "")
        for v in (
            qual_raw.get("project_title"),
            disc_meta.get("source_title"),
            source_filename,
            snapshot.get("procurement_type"),
            snapshot.get("submission_method"),
            qual_raw.get("executive_summary"),
        )
    )
    for pat, label in (
        (r"\b(?:rfp|request\s+for\s+proposals?)\b", "RFP"),
        (r"\b(?:rfq|request\s+for\s+quotations?)\b", "RFQ"),
        (r"\b(?:rfi|request\s+for\s+information)\b", "RFI"),
        (r"\b(?:eoi|expression\s+of\s+interest)\b", "EOI"),
        (r"\b(?:ifb|invitation\s+for\s+bids?)\b", "IFB"),
        (r"\b(?:nit|notice\s+inviting\s+tenders?)\b", "NIT"),
        (r"\b(?:sow|statement\s+of\s+work)\b", "SOW"),
        (r"\b(?:re-?tender|tender\s+notice|tenders?)\b", "Tender"),
    ):
        if re.search(pat, hay, re.IGNORECASE):
            return label
    return "Tender"


INTERNAL_WORKSPACE_PREFIX = "bench-"  # benchmark and test runs: real workspaces while they run, never bids


def list_workspace_summaries(root_dir: Path) -> List[Dict[str, Any]]:
    """Scans workspaces/<rfp_id>/ and returns normalized rich status summaries for cards and selectors."""
    workspaces_dir = root_dir / "workspaces"
    items: List[Dict[str, Any]] = []
    if not workspaces_dir.is_dir():
        return items

    for entry in sorted(workspaces_dir.iterdir()):
        if not entry.is_dir() or entry.name.startswith((".", "_", INTERNAL_WORKSPACE_PREFIX)):
            continue
        state_file = entry / "state.json"
        if not state_file.is_file():
            continue
        record: Dict[str, Any] = {
            "id": entry.name,
            "rfp_id": entry.name,
            "name": entry.name.upper(),
            "folders": sorted(p.name for p in entry.iterdir() if p.is_dir()),
        }
        raw = read_json_safe(state_file)
        disc_meta: Dict[str, Any] = {}
        if isinstance(raw, dict):
            disc_meta = dict(raw.get("discovery_metadata") or {})
            record.update(
                {
                    "rfp_id": raw.get("rfp_id", entry.name),
                    "source_filename": raw.get("source_filename"),
                    "source_files": raw.get("source_files", []),
                    "intake_status": raw.get("intake_status", "READY"),
                    "intake_error": raw.get("intake_error"),
                    "current_stage": normalize_pipeline_stage(raw.get("current_stage")),
                    "qualification_decision": raw.get("qualification_decision"),
                    "risk_acknowledged": bool(raw.get("risk_acknowledged", False)),
                    "stage_runs": raw.get("stage_runs", {}),
                    "updated_at": raw.get("updated_at"),
                }
            )

        # Attach rich card summary metrics from Gate 1 qualification & parsed structure
        artifacts_dir = entry / "artifacts"
        qual_raw = read_json_safe(artifacts_dir / "01_qualification.json")
        if isinstance(qual_raw, dict):
            reqs = qual_raw.get("requirements") or []
            g_cnt = sum(1 for r in reqs if str(r.get("status") or "").upper() == "GREEN")
            y_cnt = sum(1 for r in reqs if str(r.get("status") or "").upper() == "YELLOW")
            r_cnt = sum(1 for r in reqs if str(r.get("status") or "").upper() == "RED")
            exec_sum = str(qual_raw.get("executive_summary") or "").strip()
            kff = qual_raw.get("key_facts_and_figures") if isinstance(qual_raw.get("key_facts_and_figures"), dict) else {}
            snapshot = kff.get("opportunity_snapshot") if isinstance(kff.get("opportunity_snapshot"), dict) else {}
            record.update(
                {
                    "project_title": str(qual_raw.get("project_title") or disc_meta.get("source_title") or entry.name).strip(),
                    "client_name": str(qual_raw.get("client_name") or disc_meta.get("organization") or "").strip(),
                    "submission_deadline": qual_raw.get("submission_deadline") or disc_meta.get("deadline"),
                    "bid_security": _extract_bid_security_short(snapshot.get("bid_security")),
                    "bid_type": _extract_bid_type_short(qual_raw, snapshot, disc_meta, raw.get("source_filename") if isinstance(raw, dict) else None),
                    "executive_summary": (exec_sum[:210] + "…") if len(exec_sum) > 210 else exec_sum,
                    "green_count": g_cnt,
                    "yellow_count": y_cnt,
                    "red_count": r_cnt,
                    "total_requirements": len(reqs),
                }
            )
        else:
            record.update(
                {
                    "project_title": str(disc_meta.get("source_title") or entry.name).strip(),
                    "client_name": str(disc_meta.get("organization") or "").strip(),
                    "submission_deadline": disc_meta.get("deadline"),
                    "bid_type": _extract_bid_type_short({}, {}, disc_meta, raw.get("source_filename") if isinstance(raw, dict) else None),
                }
            )

        parsed_raw = read_json_safe(artifacts_dir / "00_parsed_structure.json")
        if isinstance(parsed_raw, dict):
            pg = parsed_raw.get("page_or_sheet_count") or parsed_raw.get("page_count")
            if pg:
                record["page_count"] = int(pg)

        if not record.get("updated_at"):
            try:
                record["updated_at"] = datetime.fromtimestamp(state_file.stat().st_mtime, tz=timezone.utc).isoformat()
            except Exception:
                pass

        items.append(record)
    return items


def delete_workspace(root_dir: Path, rfp_id: str) -> Dict[str, Any]:
    """Safely deletes a workspace directory and clears any Discovery promoted link for that rfp_id."""
    import os
    import stat

    clean_id = validate_rfp_slug(rfp_id)
    workspaces_dir = (root_dir / "workspaces").resolve()
    target_dir = (workspaces_dir / clean_id).resolve()
    if not is_safe_subpath(workspaces_dir, clean_id):
        raise ValueError(f"Invalid workspace path for '{rfp_id}'.")
    if not target_dir.is_dir():
        raise FileNotFoundError(f"Workspace '{clean_id}' not found.")

    def _on_rm_error(func, path, _exc_info):
        os.chmod(path, stat.S_IWRITE)
        func(path)

    shutil.rmtree(target_dir, onerror=_on_rm_error)

    # Un-promote its discovery tender now; Discovery also releases any orphan on its next read.
    from engines.discovery.core.repository import (
        discovery_database_url,
        release_orphaned_promotions,
        resolve_discovery_data_dir,
    )
    from server.core.database import session_scope

    unlinked: List[str] = []
    try:
        with session_scope(root_dir, database_url=discovery_database_url(root_dir)) as session:
            unlinked = release_orphaned_promotions(session, workspaces_dir, resolve_discovery_data_dir(root_dir))
    except Exception as exc:
        logger.warning("Workspace %s deleted but its discovery link was not released yet: %s", clean_id, exc)

    return {"status": "deleted", "rfp_id": clean_id, "discovery_unlinked": len(unlinked)}


def ingest_uploaded_files(
    root_dir: Path,
    rfp_id: str,
    files: List[Tuple[str, Any]],
    append: bool = False,
) -> WorkspaceState:
    """Streams, verifies magic-bytes/limits, and ingests 1 or more uploaded files into one RFP workspace."""
    clean_id = validate_rfp_slug(rfp_id)
    if not files:
        raise ValueError("At least one uploaded file is required.")

    with tempfile.TemporaryDirectory() as tmp_dir:
        staged: List[Path] = []
        for idx, (raw_name, file_obj) in enumerate(files):
            safe_name = sanitize_filename(raw_name or f"document_{idx + 1}.bin")
            ext = has_allowed_extension(safe_name, ALLOWED_RFP_EXTENSIONS)
            tmp_path = Path(tmp_dir) / f"{idx:02d}_{safe_name}"
            # Keep target filename clean without numeric prefix while isolating collisions
            clean_dest = Path(tmp_dir) / safe_name
            target = clean_dest if not clean_dest.exists() else tmp_path
            stream_upload_to_path(file_obj, target, max_bytes=MAX_RFP_UPLOAD_BYTES)
            validate_uploaded_file_bytes(target, ext=ext, max_pdf_pages=MAX_RFP_PDF_PAGES)
            staged.append(target)

        pipeline = BidPipeline(root_dir=root_dir)
        if append:
            return pipeline.append_input_files(rfp_id=clean_id, input_files=staged)
        return pipeline.create_workspace(rfp_id=clean_id, input_files=staged)


def ingest_uploaded_file(root_dir: Path, rfp_id: str, filename: str, file_obj: Any) -> WorkspaceState:
    """Single-file wrapper around `ingest_uploaded_files`."""
    return ingest_uploaded_files(root_dir=root_dir, rfp_id=rfp_id, files=[(filename, file_obj)], append=False)


# ---------------------------------------------------------------------------
# Workspace Notifications & Background Async Intake Queue
# ---------------------------------------------------------------------------


def _notifications_file(root_dir: Path) -> Path:
    return ensure_runtime_data_dir(root_dir) / "notifications.json"


def list_notifications(root_dir: Path, limit: int = 40) -> List[Dict[str, Any]]:
    with _NOTIFY_LOCK:
        items = read_json_safe(_notifications_file(root_dir), default=[])
        if not isinstance(items, list):
            return []
        return items[:limit]


def append_notification(
    root_dir: Path,
    rfp_id: str,
    title: str,
    message: str,
    kind: str = "intake_ready",
) -> Dict[str, Any]:
    entry = {
        "id": f"ntf_{uuid.uuid4().hex[:10]}",
        "rfp_id": rfp_id,
        "title": title,
        "message": message,
        "kind": kind,
        "read": False,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    with _NOTIFY_LOCK:
        path = _notifications_file(root_dir)
        items = read_json_safe(path, default=[])
        if not isinstance(items, list):
            items = []
        items.insert(0, entry)
        atomic_write_json(path, items[:60])
    return entry


def mark_notification_read(root_dir: Path, notification_id: str) -> bool:
    with _NOTIFY_LOCK:
        path = _notifications_file(root_dir)
        items = read_json_safe(path, default=[])
        if not isinstance(items, list):
            return False
        updated = False
        for item in items:
            if isinstance(item, dict) and item.get("id") == notification_id:
                item["read"] = True
                updated = True
        if updated:
            atomic_write_json(path, items)
        return updated


def mark_rfp_notifications_read(root_dir: Path, rfp_id: str) -> int:
    with _NOTIFY_LOCK:
        path = _notifications_file(root_dir)
        items = read_json_safe(path, default=[])
        if not isinstance(items, list):
            return 0
        count = 0
        for item in items:
            if isinstance(item, dict) and item.get("rfp_id") == rfp_id and not item.get("read"):
                item["read"] = True
                count += 1
        if count > 0:
            atomic_write_json(path, items)
        return count


def _set_intake_status(sm: StateManager, status: str, error: Optional[str] = None) -> None:
    try:
        st = sm.load()
        st.intake_status = status
        st.intake_error = error
        sm.save(st)
    except Exception:
        pass


def trigger_async_intake(root_dir: Path, rfp_id: str) -> None:
    """Queues background Stage 1 3-document qualification intake for `rfp_id` cleanly."""
    clean_id = validate_rfp_slug(rfp_id)
    ws_dir = (root_dir / "workspaces" / clean_id).resolve()
    sm = StateManager(ws_dir)
    _set_intake_status(sm, "QUEUED", None)

    def _worker() -> None:
        try:
            _set_intake_status(sm, "GENERATING_DOCS", None)
            from server.orchestrator.runner import OrchestratorRunner

            result = OrchestratorRunner(root_dir=root_dir).run_stage(
                rfp_id=clean_id,
                stage="QUALIFICATION",
                auto_advance=False,
            )
            _set_intake_status(sm, "READY_FOR_GATE_1", None)
            append_notification(
                root_dir,
                rfp_id=clean_id,
                kind="intake_ready",
                title=f"Update in {clean_id}",
                message="Go/No-Go Decision, Requirements Citations, and Management Overview are ready for review.",
            )
            sm.append_event("INTAKE_BACKGROUND_DONE", {"rfp_id": clean_id, "artifacts": result.get("artifacts_produced", [])})
        except Exception as exc:
            _set_intake_status(sm, "FAILED", str(exc))
            append_notification(
                root_dir,
                rfp_id=clean_id,
                kind="intake_failed",
                title=f"Intake attention in {clean_id}",
                message=f"Automated qualification review failed: {exc}",
            )
        finally:
            with _INTAKE_LOCK:
                _ACTIVE_INTAKE_THREADS.pop(clean_id, None)

    with _INTAKE_LOCK:
        existing = _ACTIVE_INTAKE_THREADS.get(clean_id)
        if existing and existing.is_alive():
            return
        t = threading.Thread(target=_worker, name=f"intake-{clean_id}", daemon=True)
        _ACTIVE_INTAKE_THREADS[clean_id] = t
        t.start()


_UI_VISIBLE_ARTIFACT_PREFIXES = (
    "01_overview_and_gaps.md",
    "02a_",
    "02b_",
    "03_",
    "04_",
    "05_",
)


def _is_ui_visible_deliverable(sub: str, filename: str) -> bool:
    low = filename.lower()
    if sub == "output":
        return low.endswith(".docx")
    if sub == "artifacts":
        return low.endswith(".md") and any(low.startswith(p) for p in _UI_VISIBLE_ARTIFACT_PREFIXES)
    return False


def collect_project_artifacts(root_dir: Path, project_id: str) -> List[Dict[str, Any]]:
    """Lists user-facing human deliverables (Overview & Gaps, Stage 2–5 drafts, and exported .docx)."""
    ws_dir = root_dir / "workspaces" / project_id
    if not ws_dir.is_dir():
        return []

    artifacts: List[Dict[str, Any]] = []
    for sub in ("artifacts", "output"):
        sub_dir = ws_dir / sub
        if not sub_dir.is_dir():
            continue
        for f in sorted(sub_dir.iterdir()):
            if not f.is_file() or not _is_ui_visible_deliverable(sub, f.name):
                continue
            rel = f"{sub}/{f.name}"
            meta = classify_workspace_file(rel)
            ext = f.suffix.lower()
            content = (
                f.read_text(encoding="utf-8", errors="replace")
                if ext in {".md", ".txt", ".json", ".yaml", ".yml"}
                else ""
            )
            artifacts.append(
                {
                    "id": rel,
                    "filename": rel,
                    "title": meta["title"],
                    "description": describe_workspace_file(
                        f.name,
                        f"Source document ({f.name})" if sub == "input" else f"Workspace artifact: {f.name}",
                    ),
                    "kind": meta["kind"],
                    "agent": meta["agent"],
                    "updatedAt": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(),
                    "sizeBytes": f.stat().st_size,
                    "content": content,
                }
            )
    return artifacts


def resolve_project_artifact_path(root_dir: Path, project_id: str, filepath: str) -> Path:
    """Resolves a deliverable inside workspace root, artifacts/, or output/ with traversal checks."""
    ws_dir = root_dir / "workspaces" / project_id
    if not ws_dir.is_dir():
        raise FileNotFoundError(f"Workspace '{project_id}' not found.")

    clean_rel = filepath.strip().lstrip("/\\")
    for base in (ws_dir, ws_dir / "artifacts", ws_dir / "output"):
        candidate = base / clean_rel
        if candidate.is_file():
            return is_safe_subpath(base, clean_rel)
    raise FileNotFoundError(f"Artifact '{filepath}' not found.")
