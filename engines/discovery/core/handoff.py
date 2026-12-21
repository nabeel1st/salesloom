"""Department 1 -> Department 2 Promotion Bridge & Generic Anchor Resolver (`engines/discovery/`).

Validates local PDF attachments (`MISSING_ATTACHMENT` gate), resolves generic labels such as
`Download Now` using PDF filenames/Page-1 text, and promotes shortlisted tenders into
`workspaces/<rfp_id>/` via `BidPipeline`, writing discovery metadata directly inside `state.json`.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import unquote, urlparse

from sqlalchemy import select

from engines.qualifier.core.archive_unpacker import (
    is_archive_path,
    is_readable_doc_path,
    unpack_and_collect_documents,
)
from engines.discovery.core.repository import (
    TenderRow,
    load_discovery_settings,
    query_tenders,
    save_tender_archive_atomically,
    sync_archive_record_to_db,
    write_filtered_snapshots,
)
from engines.discovery.core.schemas import TenderArchiveRecord, TenderLifecycleStatus
from server.core.database import resolve_database_url, session_scope
from server.core.pipeline import BidPipeline
from server.core.state import StateManager

_GENERIC_ANCHORS = {"download now", "download", "advertisement", "view", "detail", "details", "click here"}


def resolve_listing_context_hint(archive_dir: Path, raw_title: str) -> str:
    """Enriches generic anchor titles (e.g. 'Download Now') using PDF filename or Page-1 text."""
    clean = (raw_title or "").strip()
    is_generic = clean.lower() in _GENERIC_ANCHORS or len(clean) < 12
    parts: List[str] = [clean] if clean else []

    files_dir = archive_dir / "files"
    local_pdfs = sorted(p for p in files_dir.glob("*") if p.is_file() and p.stat().st_size > 0) if files_dir.is_dir() else []

    if is_generic:
        att_urls_path = archive_dir / "attachment_urls.json"
        if att_urls_path.is_file():
            try:
                urls = json.loads(att_urls_path.read_text(encoding="utf-8"))
                from engines.discovery.agent.fetcher import filename_from_url

                for u in urls[:3]:
                    own = filename_from_url(str(u)) or unquote(Path(urlparse(str(u)).path).name)
                    fname = Path(own).stem.replace("-", " ").replace("_", " ").strip()
                    if fname and len(fname) >= 4:
                        parts.append(fname)
            except Exception:
                pass
        for lp in local_pdfs[:2]:
            fname = re.sub(r"^v\d+_", "", lp.stem).replace("-", " ").replace("_", " ").strip()
            if fname.lower() in ("force download", "download", "attachment"):
                continue
            if fname and fname not in parts:
                parts.append(fname)

    # Lightweight Page-1 peek (<15ms) via PyMuPDF when a local PDF exists and text is still short/generic
    if local_pdfs and (is_generic or len(" ".join(parts)) < 35):
        first_pdf = next((p for p in local_pdfs if p.suffix.lower() == ".pdf"), None)
        if first_pdf is not None:
            try:
                import fitz

                with fitz.open(str(first_pdf)) as doc:
                    if len(doc) > 0:
                        pg1 = re.sub(r"\s+", " ", doc[0].get_text("text") or "").strip()[:450]
                        if pg1:
                            parts.append(pg1)
            except Exception:
                pass

    return " | ".join(dict.fromkeys(p for p in parts if p))


def _with_exact_names(files: List[Path], rec: TenderArchiveRecord, stage_dir: Path) -> List[Path]:
    """The bid receives each document under its own name ("Bidding Document.pdf"), never the archive's "v1_" prefix or
    a portal script name ("force_download.pdf"). Renamed copies are staged beside the archive; originals are untouched."""
    from engines.discovery.agent.fetcher import exact_attachment_name

    urls = {a.filename: a.source_url for a in rec.attachments or []}
    named: List[Path] = []
    taken: set = set()
    for path in files:
        name = exact_attachment_name(path.name, urls.get(path.name, ""))
        base, n = name, 2
        while name.lower() in taken:
            name = f"{Path(base).stem} - {n}{Path(base).suffix}"
            n += 1
        taken.add(name.lower())
        if name == path.name:
            named.append(path)
            continue
        stage_dir.mkdir(parents=True, exist_ok=True)
        target = stage_dir / name
        shutil.copy2(path, target)
        named.append(target)
    return named


def _make_rfp_slug(portal_id: str, title: str, dedup_key: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9_-]+", "-", f"{portal_id}-{title[:32]}".lower()).strip("-")
    base = re.sub(r"-{2,}", "-", base) or portal_id
    return f"{base[:44]}-{dedup_key[:6]}"


def _target_rfp_id(rec: TenderArchiveRecord, rfp_id: Optional[str] = None) -> str:
    """The bid workspace id a tender is (or will be) promoted to."""
    raw_slug = rfp_id or _make_rfp_slug(rec.portal_id, rec.title, rec.dedup_key)
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", raw_slug).strip("-")[:64] or _make_rfp_slug(rec.portal_id, rec.title, rec.dedup_key)


def planned_rfp_id(root_dir: Path | str, dedup_key: str, rfp_id: Optional[str] = None) -> Optional[str]:
    """The bid workspace id a tender will be promoted to, known before promotion starts (so the UI can open the bid's
    qualification page and follow its progress there). None when the tender is unknown."""
    base = Path(root_dir).resolve()
    cfg = load_discovery_settings(base)
    stor_cfg = cfg.get("storage") or {}
    tenders_root = base / str(stor_cfg.get("tenders_dir", "engines/discovery/data"))
    db_url = resolve_database_url(base, f"{tenders_root}/{stor_cfg.get('database_filename', 'discovery.db')}")
    try:
        with session_scope(base, database_url=db_url) as session:
            row = session.execute(select(TenderRow).where(TenderRow.dedup_key == dedup_key)).scalar_one_or_none()
            archive_dir = Path(row.archive_dir) if row is not None and row.archive_dir else None
        if archive_dir is None or not (archive_dir / "tender_record.json").is_file():
            return None
        rec = TenderArchiveRecord.model_validate_json((archive_dir / "tender_record.json").read_text(encoding="utf-8"))
        return _target_rfp_id(rec, rfp_id)
    except Exception:
        return None


def select_batch_for_promotion(root_dir: Path | str, *, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Queries `discovery.db` for unpromoted `CANDIDATE_IN_DOMAIN` tenders capped by `max_auto_qualify_per_run`."""
    base = Path(root_dir).resolve()
    cfg = load_discovery_settings(base)
    cap = limit if limit is not None else int((cfg.get("handoff") or {}).get("max_auto_qualify_per_run", 5))
    db_url = resolve_database_url(base, f"{cfg.get('storage', {}).get('tenders_dir', 'engines/discovery/data')}/{cfg.get('storage', {}).get('database_filename', 'discovery.db')}")
    with session_scope(base, database_url=db_url) as session:
        return query_tenders(
            session,
            l1_status="CANDIDATE_IN_DOMAIN",
            exclude_lifecycle=TenderLifecycleStatus.PROMOTED.value,
            limit=max(1, int(cap)),
        )


def promote_tender_to_workspace(
    root_dir: Path | str,
    *,
    dedup_key: str,
    rfp_id: Optional[str] = None,
    download_if_missing: bool = False,
    cancel_event: Optional[threading.Event] = None,
    on_reading: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    """Promotes a qualified discovery tender cleanly into `workspaces/<rfp_id>/` for Dept 2 -> Dept 4.
    `on_reading` is called when the documents are ready and reading them starts (for progress reporting)."""
    base = Path(root_dir).resolve()
    cfg = load_discovery_settings(base)
    handoff_cfg = cfg.get("handoff") or {}
    require_att = bool(handoff_cfg.get("require_local_attachment", True))
    stor_cfg = cfg.get("storage") or {}
    tenders_root = base / str(stor_cfg.get("tenders_dir", "engines/discovery/data"))
    db_url = resolve_database_url(base, f"{tenders_root}/{stor_cfg.get('database_filename', 'discovery.db')}")

    with session_scope(base, database_url=db_url) as session:
        row = session.execute(select(TenderRow).where(TenderRow.dedup_key == dedup_key)).scalar_one_or_none()
        if row is None or not row.archive_dir:
            return {"status": "NOT_FOUND", "dedup_key": dedup_key}
        arch_dir = Path(row.archive_dir)
        files_dir = arch_dir / "files"
        local_files = sorted(p for p in files_dir.glob("*") if p.is_file() and p.stat().st_size > 0) if files_dir.is_dir() else []

    if cancel_event is not None and cancel_event.is_set():
        return {"status": "STOPPED", "dedup_key": dedup_key}

    has_usable_local = any(is_readable_doc_path(p) or is_archive_path(p) for p in local_files)
    hints_path = arch_dir / "attachment_urls.json"
    pending_remote_links = False
    if hints_path.is_file():
        try:
            cached_hints = json.loads(hints_path.read_text(encoding="utf-8"))
            if isinstance(cached_hints, list) and len(cached_hints) > len(local_files):
                pending_remote_links = True
        except Exception:
            pass
    if (not local_files or not has_usable_local or pending_remote_links) and download_if_missing:
        from engines.discovery.agent.scout import DiscoveryToolRuntime

        DiscoveryToolRuntime(base).tool_download_tender_files(dedup_key=dedup_key)
        local_files = sorted(p for p in files_dir.glob("*") if p.is_file() and p.stat().st_size > 0) if files_dir.is_dir() else []

    if cancel_event is not None and cancel_event.is_set():
        return {"status": "STOPPED", "dedup_key": dedup_key}

    if require_att and not local_files:
        return {"status": "MISSING_ATTACHMENT", "dedup_key": dedup_key, "title": row.title, "portal_id": row.portal_id}

    unpack_res = unpack_and_collect_documents(local_files, extract_root=arch_dir / "unpacked")
    clean_files = list(unpack_res.files)
    if require_att and not clean_files:
        detail = f" ({'; '.join(unpack_res.warnings[:2])})" if unpack_res.warnings else ""
        return {"status": "MISSING_ATTACHMENT", "dedup_key": dedup_key, "reason": f"No supported document found in downloaded files{detail}."}

    rec_path = arch_dir / "tender_record.json"
    rec = TenderArchiveRecord.model_validate_json(rec_path.read_text(encoding="utf-8"))
    clean_files = _with_exact_names(clean_files, rec, arch_dir / "named")
    target_rfp_id = _target_rfp_id(rec, rfp_id)

    pipeline = BidPipeline(root_dir=base)
    ws_dir = (pipeline.workspaces_dir / target_rfp_id).resolve()
    if (ws_dir / "state.json").is_file():
        synced_corrigenda: List[str] = []
        in_dir = ws_dir / "input"
        in_dir.mkdir(parents=True, exist_ok=True)
        existing_hashes: Dict[str, str] = {}
        for ex in in_dir.iterdir():
            if ex.is_file():
                existing_hashes[ex.name] = hashlib.sha256(ex.read_bytes()).hexdigest()
        for cf in clean_files:
            cf_hash = hashlib.sha256(cf.read_bytes()).hexdigest()
            if cf_hash in existing_hashes.values():
                continue
            dest_name = cf.name
            if dest_name in existing_hashes:
                dest_name = f"{cf.stem}_{len(existing_hashes) + 1}{cf.suffix}"
            shutil.copy2(cf, in_dir / dest_name)
            existing_hashes[dest_name] = cf_hash
            synced_corrigenda.append(dest_name)

        meta_dirty = False
        if rec.promoted_rfp_id != target_rfp_id or rec.lifecycle_status != TenderLifecycleStatus.PROMOTED:
            rec.lifecycle_status = TenderLifecycleStatus.PROMOTED
            rec.promoted_rfp_id = target_rfp_id
            save_tender_archive_atomically(arch_dir, rec)
            with session_scope(base, database_url=db_url) as session:
                sync_archive_record_to_db(session, rec, archive_dir=arch_dir)
                write_filtered_snapshots(session, tenders_root)
        if synced_corrigenda:
            sm_existing = StateManager(ws_dir)
            st_existing = sm_existing.load()
            prev_corr = list(st_existing.discovery_metadata.get("corrigenda_synced") or [])
            st_existing.discovery_metadata["corrigenda_synced"] = list(dict.fromkeys([*prev_corr, *synced_corrigenda]))
            st_existing.discovery_metadata["corrigenda_history"] = list(rec.corrigenda_history or [])
            sm_existing.save(st_existing)
            meta_dirty = True
        return {
            "status": "ALREADY_PROMOTED",
            "dedup_key": dedup_key,
            "rfp_id": target_rfp_id,
            "workspace": str(ws_dir),
            "corrigenda_synced": synced_corrigenda,
            "requires_requalify": bool(synced_corrigenda and meta_dirty),
        }

    if on_reading is not None:
        on_reading()  # the documents are in hand; reading them (the long part) starts now
    try:
        state = pipeline.create_workspace(rfp_id=target_rfp_id, input_files=clean_files, cancel_event=cancel_event)
    except InterruptedError:
        if ws_dir.exists() and not (ws_dir / "artifacts" / "01_qualification.json").exists():
            shutil.rmtree(ws_dir, ignore_errors=True)
        return {"status": "STOPPED", "dedup_key": dedup_key, "rfp_id": target_rfp_id}

    if cancel_event is not None and cancel_event.is_set():
        shutil.rmtree(ws_dir, ignore_errors=True)
        return {"status": "STOPPED", "dedup_key": dedup_key, "rfp_id": target_rfp_id}
    state.discovery_metadata = {
        "dedup_key": rec.dedup_key,
        "portal_id": rec.portal_id,
        "tender_ref": rec.tender_ref,
        "source_title": rec.title,
        "organization": rec.organization,
        "detail_url": rec.detail_url,
        "deadline": rec.deadline,
        "l1_status": rec.domain_verdict.status.value if rec.domain_verdict else None,
        "l1_score": float(rec.domain_verdict.score_hint) if rec.domain_verdict else 0.0,
        "l1_matched_terms": list(rec.domain_verdict.matched_include_terms) if rec.domain_verdict else [],
    }
    StateManager(ws_dir).save(state)

    rec.lifecycle_status = TenderLifecycleStatus.PROMOTED
    rec.promoted_rfp_id = target_rfp_id
    save_tender_archive_atomically(arch_dir, rec)
    with session_scope(base, database_url=db_url) as session:
        sync_archive_record_to_db(session, rec, archive_dir=arch_dir)
        write_filtered_snapshots(session, tenders_root)

    return {"status": "PROMOTED", "dedup_key": dedup_key, "rfp_id": target_rfp_id, "workspace": str(ws_dir), "files": [p.name for p in clean_files]}


def promote_and_qualify(
    root_dir: Path | str,
    *,
    dedup_key: Optional[str] = None,
    auto_batch: bool = False,
    limit: Optional[int] = None,
    rfp_id: Optional[str] = None,
    download_if_missing: bool = True,
    dry_run: bool = False,
    force_rerun: bool = False,
    groq_client: Optional[Any] = None,
    cancel_event: Optional[threading.Event] = None,
    progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """End-to-end Module 1 coordinator: Discovery -> Extraction -> company knowledge -> Gate 1 (stops at AWAITING_GATE)."""
    base = Path(root_dir).resolve()
    cfg = load_discovery_settings(base)
    max_cap = int((cfg.get("handoff") or {}).get("max_auto_qualify_per_run", 5))
    effective_cap = max(1, min(int(limit), max_cap)) if limit is not None else max_cap

    if dedup_key:
        clean_dk = dedup_key.strip()
        resolved_title = ""
        try:
            stor = cfg.get("storage") or {}
            db_rel = f"{stor.get('tenders_dir', 'engines/discovery/data')}/{stor.get('database_filename', 'discovery.db')}"
            db_url = resolve_database_url(base, db_rel)
            with session_scope(base, database_url=db_url) as s_lookup:
                t_row = s_lookup.execute(select(TenderRow).where(TenderRow.dedup_key == clean_dk)).scalar_one_or_none()
                if t_row and t_row.title:
                    resolved_title = re.sub(r"^(?:[>»•|]+|\-\s+)+", "", t_row.title).strip() or t_row.title
        except Exception:
            resolved_title = ""
        targets = [{"dedup_key": clean_dk, "title": resolved_title or "Selected tender"}]
        mode = "single"
    elif auto_batch:
        targets = select_batch_for_promotion(base, limit=effective_cap)
        mode = "auto_batch"
    else:
        raise ValueError("Specify dedup_key for single tender or auto_batch=True for CANDIDATE_IN_DOMAIN batch.")

    if dry_run:
        return {
            "mode": mode,
            "dry_run": True,
            "cap": effective_cap,
            "candidates": [
                {
                    "dedup_key": t.get("dedup_key"),
                    "portal_id": t.get("portal_id"),
                    "title": t.get("title"),
                    "l1_status": t.get("l1_status"),
                    "l1_score": t.get("l1_score"),
                    "lifecycle_status": t.get("lifecycle_status"),
                }
                for t in targets
            ],
            "qualified": [],
            "skipped": [],
            "errors": [],
        }

    from server.core.registry import append_notification
    from server.core.schemas import PipelineStage, StageRunStatus
    from server.orchestrator.runner import OrchestratorRunner

    runner = OrchestratorRunner(root_dir=base)
    if groq_client is not None:
        runner.groq_client = groq_client

    qualified: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    stopped = False
    total_targets = len(targets)

    for idx, item in enumerate(targets):
        if cancel_event is not None and cancel_event.is_set():
            stopped = True
            break
        dk = str(item.get("dedup_key") or "").strip()
        if not dk:
            continue
        clean_title = re.sub(r"^(?:[>»•|]+|\-\s+)+", "", str(item.get("title") or "")).strip() or "Selected tender"
        step_pct_start = round((idx / max(1, total_targets)) * 100)
        item_rfp = planned_rfp_id(base, dk, rfp_id if dedup_key else None)

        def report(step: int, pct: int, text: str) -> None:
            # every update names the bid, so its qualification page can follow the progress
            if progress_cb:
                progress_cb({"items_done": idx, "items_total": total_targets, "step_index": step, "steps_total": 4,
                             "progress_pct": pct, "current_title": clean_title, "current_step": text, "rfp_id": item_rfp})

        report(1, max(8, step_pct_start + round(8 / max(1, total_targets))),
               "Checking attachments, downloading missing files and unpacking archives...")
        promo = promote_tender_to_workspace(
            base,
            dedup_key=dk,
            rfp_id=rfp_id if dedup_key else None,
            download_if_missing=download_if_missing,
            cancel_event=cancel_event,
            on_reading=lambda: report(2, max(20, step_pct_start + round(20 / max(1, total_targets))),
                                      "Reading the tender documents, page by page..."),
        )
        p_status = promo.get("status")
        if p_status == "STOPPED" or (cancel_event is not None and cancel_event.is_set()):
            stopped = True
            break
        if p_status in {"NOT_FOUND", "MISSING_ATTACHMENT"}:
            skipped.append(promo)
            continue

        target_rfp = str(promo["rfp_id"])
        item_rfp = target_rfp
        ws_dir = Path(promo["workspace"])
        qual_json = ws_dir / "artifacts" / "01_qualification.json"
        if p_status == "ALREADY_PROMOTED" and qual_json.is_file() and not force_rerun and not promo.get("requires_requalify"):
            skipped.append({**promo, "reason": "Workspace already evaluated and up to date."})
            continue

        if p_status == "ALREADY_PROMOTED" and (force_rerun or promo.get("requires_requalify")):
            report(2, max(20, step_pct_start + round(20 / max(1, total_targets))), "Re-reading the tender documents...")
            try:
                from server.core.pipeline import BidPipeline

                bp = BidPipeline(root_dir=base)
                sm_exist = StateManager(ws_dir)
                in_dir = ws_dir / "input"
                in_files = sorted(p for p in in_dir.iterdir() if p.is_file()) if in_dir.is_dir() else []
                if in_files:
                    bp._parse_and_write_artifacts(
                        in_files, ws_dir / "artifacts", rfp_id=target_rfp, cancel_event=cancel_event
                    )
                if cancel_event is not None and cancel_event.is_set():
                    stopped = True
                    break
                st_exist = sm_exist.load()
                if PipelineStage.QUALIFICATION.value in st_exist.stage_runs:
                    st_exist.stage_runs[PipelineStage.QUALIFICATION.value].status = StageRunStatus.NOT_STARTED
                st_exist.current_stage = PipelineStage.QUALIFICATION
                sm_exist.save(st_exist)
            except InterruptedError:
                stopped = True
                break
            except Exception as exc:
                errors.append({"dedup_key": dk, "rfp_id": target_rfp, "error": f"Re-extraction failed: {exc}"})
                continue

        if cancel_event is not None and cancel_event.is_set():
            stopped = True
            break

        report(3, max(65, step_pct_start + round(65 / max(1, total_targets))),
               "Checking the requirements against company knowledge...")

        try:
            report(4, max(80, step_pct_start + round(80 / max(1, total_targets))),
                   "Writing the qualification report (overview, gaps and compliance matrix)...")
            stage_res = runner.run_stage(target_rfp, stage=PipelineStage.QUALIFICATION.value, auto_advance=False)
            st = StateManager(ws_dir).load()
            gate_rec = st.stage_runs.get(PipelineStage.QUALIFICATION.value)
            qual_payload = json.loads(qual_json.read_text(encoding="utf-8")) if qual_json.is_file() else {}
            rec_label = str(qual_payload.get("recommendation") or st.qualification_decision or "NO-GO")

            try:
                append_notification(
                    base,
                    target_rfp,
                    f"Qualification Ready: {target_rfp}",
                    f"Discovery tender evaluated ({rec_label}). Review 01_overview_and_gaps.md & Compliance Matrix.",
                    kind="review_ready",
                )
            except Exception:
                pass

            qualified.append(
                {
                    "dedup_key": dk,
                    "rfp_id": target_rfp,
                    "workspace": str(ws_dir),
                    "recommendation": rec_label,
                    "current_stage": st.current_stage.value,
                    "gate_status": gate_rec.status.value if gate_rec else StageRunStatus.AWAITING_GATE.value,
                    "artifacts": stage_res.get("artifacts_produced", []),
                    "token_usage": stage_res.get("token_usage", {}),
                    "execution_telemetry": (qual_payload.get("key_facts_and_figures") or {}).get("execution_telemetry", {}),
                }
            )
        except Exception as exc:
            errors.append({"dedup_key": dk, "rfp_id": target_rfp, "error": str(exc)})

    return {
        "status": "stopped" if stopped or (cancel_event is not None and cancel_event.is_set()) else "completed",
        "mode": mode,
        "dry_run": False,
        "cap": effective_cap,
        "promoted_count": len(qualified),
        "qualified_count": len(qualified),
        "skipped_count": len(skipped),
        "error_count": len(errors),
        "qualified": qualified,
        "skipped": skipped,
        "errors": errors,
    }
