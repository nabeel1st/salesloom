"""Shared execution timing, CPU/RAM/GPU resource profiling, and live JSONL telemetry."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Dict, Iterator, List, Optional

try:
    import psutil  # type: ignore
except Exception:  # pragma: no cover
    psutil = None  # type: ignore

_LOGGER = logging.getLogger("rfp_bid_engine.live")
_LOG_LOCK = threading.Lock()
_DEVICE_INFO_CACHE: Optional[Dict[str, Any]] = None


def detect_compute_device() -> Dict[str, Any]:
    """CPU core count and whether this process uses a CUDA GPU. Torch is asked only once something else has loaded it
    (the search models): importing it just to look takes seconds and hundreds of MB, and a process without torch
    runs on the CPU anyway. Cached once torch has answered."""
    global _DEVICE_INFO_CACHE
    if _DEVICE_INFO_CACHE is not None:
        return dict(_DEVICE_INFO_CACHE)

    info: Dict[str, Any] = {"device": "cpu", "cpu_cores": int(os.cpu_count() or 1), "gpu_name": None}
    torch = sys.modules.get("torch")
    if torch is None:
        return info
    try:
        if torch.cuda.is_available():
            info.update(device="cuda", gpu_name=torch.cuda.get_device_name(0))
    except Exception:
        pass
    _DEVICE_INFO_CACHE = info
    return dict(info)


def sample_resource_snapshot() -> Dict[str, Any]:
    """Captures current process CPU/memory/thread metrics alongside host RAM availability."""
    hw = detect_compute_device()
    snap: Dict[str, Any] = {
        "device": hw["device"],
        "cpu_cores": hw["cpu_cores"],
        "gpu_name": hw["gpu_name"],
        "process_rss_mb": 0.0,
        "process_cpu_time_s": 0.0,
        "process_threads": threading.active_count(),
        "host_ram_total_gb": 0.0,
        "host_ram_available_gb": 0.0,
        "host_ram_used_pct": 0.0,
    }
    if psutil is not None:
        try:
            proc = psutil.Process()
            mem = proc.memory_info()
            ct = proc.cpu_times()
            vm = psutil.virtual_memory()
            snap["process_rss_mb"] = round(mem.rss / (1024.0 * 1024.0), 1)
            snap["process_cpu_time_s"] = round(float(ct.user + ct.system), 3)
            snap["process_threads"] = int(proc.num_threads())
            snap["host_ram_total_gb"] = round(vm.total / (1024.0**3), 2)
            snap["host_ram_available_gb"] = round(vm.available / (1024.0**3), 2)
            snap["host_ram_used_pct"] = round(float(vm.percent), 1)
        except Exception:
            pass
    return snap


def emit_live_log(
    root_dir: Path,
    event_type: str,
    details: Optional[Dict[str, Any]] = None,
    *,
    rfp_id: Optional[str] = None,
    level: str = "INFO",
    category: str = "system",
    summary: Optional[str] = None,
) -> None:
    """Writes a structured timestamped event to runtime live.jsonl (and workspace events.jsonl if scoped)."""
    ts = datetime.now(timezone.utc).isoformat()
    payload = dict(details or {})
    if rfp_id:
        payload.setdefault("rfp_id", rfp_id)
    payload.setdefault("_level", level.upper())
    payload.setdefault("_category", category)
    if summary:
        payload.setdefault("_summary", summary)

    line_obj = {"timestamp": ts, "event_type": event_type, "details": payload}
    line = json.dumps(line_obj, ensure_ascii=False)

    with _LOG_LOCK:
        runtime_dir = root_dir / "workspaces" / "_runtime_logs"
        runtime_dir.mkdir(parents=True, exist_ok=True)
        live_file = runtime_dir / "live.jsonl"
        try:
            with open(live_file, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            if live_file.stat().st_size > 2_000_000:
                kept = live_file.read_text(encoding="utf-8", errors="replace").splitlines()[-800:]
                live_file.write_text("\n".join(kept) + "\n", encoding="utf-8")
        except Exception:
            pass

        if rfp_id:
            ws_logs = root_dir / "workspaces" / rfp_id / "logs"
            if (root_dir / "workspaces" / rfp_id).is_dir():
                ws_logs.mkdir(parents=True, exist_ok=True)
                try:
                    with open(ws_logs / "events.jsonl", "a", encoding="utf-8") as fh:
                        fh.write(line + "\n")
                except Exception:
                    pass

    _LOGGER.info("[%s] %s | %s", rfp_id or "system", event_type, summary or "")


class StageProfiler:
    """Measures wall time, CPU time, and RSS RAM delta per pipeline phase with live JSONL streaming."""

    def __init__(self, root_dir: Path, pipeline_name: str, *, rfp_id: Optional[str] = None) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.pipeline_name = pipeline_name
        self.rfp_id = rfp_id
        self.run_t0 = time.perf_counter()
        self.start_snapshot = sample_resource_snapshot()
        self.phases: List[Dict[str, Any]] = []

    @contextmanager
    def phase(
        self,
        phase_name: str,
        *,
        category: str = "agent",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Dict[str, Any]]:
        before = sample_resource_snapshot()
        t0 = time.perf_counter()
        meta: Dict[str, Any] = dict(metadata or {})

        emit_live_log(
            self.root_dir,
            "PHASE_STARTED",
            {
                "pipeline": self.pipeline_name,
                "phase": phase_name,
                "rss_mb": before["process_rss_mb"],
                "host_ram_used_pct": before["host_ram_used_pct"],
                "device": before["device"],
                "cpu_cores": before["cpu_cores"],
                **meta,
            },
            rfp_id=self.rfp_id,
            level="INFO",
            category=category,
            summary=(
                f"Started {self.pipeline_name}.{phase_name} "
                f"(RAM {before['process_rss_mb']} MB, {before['device']}/{before['cpu_cores']}c)"
            ),
        )
        status = "ok"
        err_msg: Optional[str] = None
        try:
            yield meta
        except Exception as exc:
            status = "error"
            err_msg = str(exc)
            raise
        finally:
            after = sample_resource_snapshot()
            elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
            cpu_delta_ms = int(round(max(0.0, after["process_cpu_time_s"] - before["process_cpu_time_s"]) * 1000))
            rss_delta_mb = round(after["process_rss_mb"] - before["process_rss_mb"], 1)
            rec = {
                "phase": phase_name,
                "status": status,
                "duration_ms": elapsed_ms,
                "duration_s": round(elapsed_ms / 1000.0, 2),
                "cpu_time_ms": cpu_delta_ms,
                "rss_start_mb": before["process_rss_mb"],
                "rss_end_mb": after["process_rss_mb"],
                "rss_delta_mb": rss_delta_mb,
                "host_ram_used_pct": after["host_ram_used_pct"],
                "device": after["device"],
                **meta,
            }
            if err_msg:
                rec["error"] = err_msg[:300]
            self.phases.append(rec)
            emit_live_log(
                self.root_dir,
                "PHASE_FAILED" if status == "error" else "PHASE_COMPLETED",
                {"pipeline": self.pipeline_name, **rec},
                rfp_id=self.rfp_id,
                level="ERROR" if status == "error" else ("WARN" if elapsed_ms >= 30000 else "INFO"),
                category=category,
                summary=(
                    f"{'Failed' if status == 'error' else 'Completed'} {self.pipeline_name}.{phase_name} "
                    f"in {rec['duration_s']}s (CPU {round(cpu_delta_ms / 1000.0, 2)}s | "
                    f"RSS {after['process_rss_mb']} MB ({rss_delta_mb:+.1f} MB) | {after['device']})"
                ),
            )

    def finish(self, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        end_snapshot = sample_resource_snapshot()
        total_ms = max(1, int(round((time.perf_counter() - self.run_t0) * 1000)))
        total_cpu_ms = sum(int(p.get("cpu_time_ms", 0)) for p in self.phases)
        peak_rss_mb = max(
            [self.start_snapshot["process_rss_mb"], end_snapshot["process_rss_mb"]]
            + [float(p.get("rss_end_mb", 0.0)) for p in self.phases]
        )
        enriched_phases: List[Dict[str, Any]] = []
        for p in self.phases:
            pct = round((float(p.get("duration_ms", 0)) / float(total_ms)) * 100.0, 1)
            enriched_phases.append({**p, "share_pct": pct})

        bottleneck = max(enriched_phases, key=lambda x: x.get("duration_ms", 0)) if enriched_phases else None
        summary: Dict[str, Any] = {
            "pipeline": self.pipeline_name,
            "total_duration_ms": total_ms,
            "total_duration_s": round(total_ms / 1000.0, 2),
            "total_cpu_time_ms": total_cpu_ms,
            "peak_rss_mb": round(peak_rss_mb, 1),
            "rss_net_delta_mb": round(end_snapshot["process_rss_mb"] - self.start_snapshot["process_rss_mb"], 1),
            "hardware": {
                "device": end_snapshot["device"],
                "cpu_cores": end_snapshot["cpu_cores"],
                "gpu_name": end_snapshot["gpu_name"],
                "host_ram_total_gb": end_snapshot["host_ram_total_gb"],
                "host_ram_used_pct": end_snapshot["host_ram_used_pct"],
            },
            "bottleneck_phase": (
                {
                    "phase": bottleneck["phase"],
                    "duration_s": bottleneck["duration_s"],
                    "share_pct": bottleneck["share_pct"],
                }
                if bottleneck
                else None
            ),
            "phases": enriched_phases,
        }
        if extra:
            summary.update(extra)

        b_str = (
            f"bottleneck={bottleneck['phase']} ({bottleneck['duration_s']}s / {bottleneck['share_pct']}%)"
            if bottleneck
            else "no phases"
        )
        emit_live_log(
            self.root_dir,
            "RUN_RESOURCE_BREAKDOWN",
            summary,
            rfp_id=self.rfp_id,
            level="INFO",
            category="model",
            summary=(
                f"{self.pipeline_name} finished in {summary['total_duration_s']}s | "
                f"Peak RSS {summary['peak_rss_mb']} MB | {b_str}"
            ),
        )
        return summary
