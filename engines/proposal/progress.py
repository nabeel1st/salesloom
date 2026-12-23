"""Progress of the running proposal job, per workspace, for the UI's progress bar.

The route starts a job with the phases it will run (`start`); the engine reports each phase as it goes (`step`, or a
`Tracker` for a phase made of many AI calls). Percent = finished phases' weight + the running phase's share of its
weight. Reports for a workspace with no job, or for a phase the job does not run, are ignored."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

LABELS = {
    "read": "Reading the RFP",
    "map": "Mapping requirements to company evidence",
    "plan": "Planning the proposal",
    "write": "Writing sections",
    "check": "Running checks",
}
WEIGHTS = {"read": 30, "map": 5, "plan": 10, "write": 50, "check": 5}

_LOCK = threading.Lock()
_JOBS: Dict[str, Dict[str, Any]] = {}


def _key(workspace: Path) -> str:
    return str(Path(workspace).resolve())


def start(workspace: Path, phases: List[str]) -> None:
    phases = [p for p in phases if p in WEIGHTS]
    with _LOCK:
        _JOBS[_key(workspace)] = {"phases": phases, "percent": 0, "phase": phases[0] if phases else None,
                                  "label": LABELS.get(phases[0], "") if phases else "", "done": 0, "total": 0,
                                  "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def step(workspace: Path, phase: str, done: int = 0, total: int = 1) -> None:
    with _LOCK:
        job = _JOBS.get(_key(workspace))
        if job is None or phase not in job["phases"]:
            return
        phases = job["phases"]
        before = sum(WEIGHTS[p] for p in phases[:phases.index(phase)])
        share = min(1.0, done / total) if total > 0 else 1.0
        percent = int(100 * (before + WEIGHTS[phase] * share) / sum(WEIGHTS[p] for p in phases))
        job.update(percent=max(job["percent"], min(percent, 99)), phase=phase, label=LABELS[phase],
                   done=done, total=total)


def get(workspace: Path) -> Optional[Dict[str, Any]]:
    """The running job's progress, with every phase it runs ({id, label}) and when it started, for the live panel."""
    with _LOCK:
        job = _JOBS.get(_key(workspace))
        if not job:
            return None
        return {**{k: job[k] for k in ("percent", "phase", "label", "done", "total", "started_at")},
                "phases": [{"id": p, "label": LABELS[p]} for p in job["phases"]]}


def finish(workspace: Path) -> None:
    with _LOCK:
        _JOBS.pop(_key(workspace), None)


class Tracker:
    """Counts the finished items of one phase (thread-safe, for work spread over `Ai.map`)."""

    def __init__(self, workspace: Path, phase: str, total: int) -> None:
        self.workspace, self.phase, self.total, self.done = workspace, phase, max(0, total), 0
        self._lock = threading.Lock()
        step(workspace, phase, 0, self.total or 1)

    def tick(self) -> None:
        with self._lock:
            self.done += 1
            done = self.done
        step(self.workspace, self.phase, done, self.total or 1)
