"""Unified Runtime, Telemetry & Live Logs Router (/api/logs)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from server.api.deps import ROOT_DIR
from server.shared.telemetry import sample_resource_snapshot

router = APIRouter(prefix="/api/logs", tags=["logs"])

_ALLOWED_UI_CATEGORIES = {"gateway", "model", "agent", "chat", "system", "noise"}


def _map_category(raw_cat: str, event_type: str) -> str:
    low = (raw_cat or "").strip().lower()
    if low in _ALLOWED_UI_CATEGORIES:
        return low
    if low in {"rag", "llm"} or "LLM" in event_type or "RESOURCE" in event_type:
        return "model"
    if low in {"extraction", "phase"} or "STAGE" in event_type or "PHASE" in event_type or "QUALIFICATION" in event_type:
        return "agent"
    return "system"


def _parse_log_file(path: Path, subsystem_default: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not path.is_file():
        return rows
    for idx, raw_line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines()):
        line = raw_line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
            event_type = str(ev.get("event_type", "EVENT"))
            details = ev.get("details") if isinstance(ev.get("details"), dict) else {}
            subsystem = str(details.get("rfp_id") or subsystem_default)
            raw_level = str(details.get("_level") or "").upper()
            if raw_level in {"INFO", "WARN", "ERROR", "DEBUG"}:
                level = raw_level
            elif "FAIL" in event_type or "ERROR" in event_type:
                level = "ERROR"
            elif "WARN" in event_type:
                level = "WARN"
            else:
                level = "INFO"

            category = _map_category(str(details.get("_category") or ""), event_type)
            custom_sum = str(details.get("_summary") or "").strip()
            summary = f"[{subsystem}] {custom_sum}" if custom_sum else f"[{subsystem}] {event_type}"
            clean_details = {k: v for k, v in details.items() if not str(k).startswith("_")}
            rows.append(
                {
                    "id": f"{path.parent.parent.name}-{idx}-{hash(line) & 0xFFFF:x}",
                    "timestamp": ev.get("timestamp") or datetime.now(timezone.utc).isoformat(),
                    "level": level,
                    "subsystem": subsystem,
                    "category": category,
                    "summary": summary,
                    "details": json.dumps(clean_details, indent=2, ensure_ascii=False),
                    "raw": line,
                }
            )
        except Exception:
            continue
    return rows


def _collect_recent_logs(limit: int = 100) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    seen_sigs: set[tuple[str, str]] = set()
    workspaces_dir = ROOT_DIR / "workspaces"
    candidates: List[tuple[Path, str]] = []

    runtime_live = workspaces_dir / "_runtime_logs" / "live.jsonl"
    if runtime_live.is_file():
        candidates.append((runtime_live, "runtime"))
    if workspaces_dir.is_dir():
        for ws in sorted(workspaces_dir.iterdir()):
            if ws.name.startswith("_"):
                continue
            candidates.append((ws / "logs" / "events.jsonl", ws.name))

    for file_path, sub in candidates:
        for row in _parse_log_file(file_path, sub):
            sig = (row["timestamp"], row["summary"])
            if sig in seen_sigs:
                continue
            seen_sigs.add(sig)
            entries.append(row)

    entries.sort(key=lambda e: str(e.get("timestamp", "")))
    return entries[-limit:]


@router.get("/gateway")
def get_gateway_logs(limit: int = Query(default=200, ge=1, le=1000)) -> dict:
    entries = _collect_recent_logs(limit=limit)
    return {
        "success": True,
        "connected": True,
        "file": str(ROOT_DIR / "workspaces" / "_runtime_logs" / "live.jsonl"),
        "system_resources": sample_resource_snapshot(),
        "entries": entries,
    }


@router.get("/gateway/stream")
async def stream_gateway_logs() -> StreamingResponse:
    async def _gen():
        initial_entries = _collect_recent_logs(limit=100)
        initial = {
            "connected": True,
            "system_resources": sample_resource_snapshot(),
            "entries": initial_entries,
        }
        yield f"event: init\ndata: {json.dumps(initial)}\n\n"
        last_sig = (
            (initial_entries[-1]["id"], initial_entries[-1]["timestamp"])
            if initial_entries
            else ("", "")
        )
        ticks = 0
        while True:
            await asyncio.sleep(1.5)
            ticks += 1
            current = _collect_recent_logs(limit=100)
            cur_sig = (current[-1]["id"], current[-1]["timestamp"]) if current else ("", "")
            if cur_sig != last_sig:
                last_sig = cur_sig
                payload = {
                    "connected": True,
                    "system_resources": sample_resource_snapshot(),
                    "entries": current,
                }
                yield f"event: log\ndata: {json.dumps(payload)}\n\n"
            elif ticks % 3 == 0:
                hb = {"system_resources": sample_resource_snapshot()}
                yield f"event: ping\ndata: {json.dumps(hb)}\n\n"

    return StreamingResponse(_gen(), media_type="text/event-stream")
