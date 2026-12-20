"""Atomic workspace state management, artifact hashing, baseline diffs, and JSONL event log."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.core.schemas import WorkspaceState
from server.shared.io import replace_with_retry


def compute_sha256(file_path: Path) -> str:
    """Computes the SHA-256 hex digest of a file using 64 KB streaming chunks."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class StateManager:
    """Manages atomic state.json persistence, single-file diff baselines, unified diffs, and JSONL event logs."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.artifacts_dir = workspace_dir / "artifacts"
        self.snapshots_dir = workspace_dir / ".snapshots"
        self.baselines_file = self.snapshots_dir / "baselines.json"
        self.input_dir = workspace_dir / "input"
        self.output_dir = workspace_dir / "output"
        self.evidence_dir = workspace_dir / "evidence"
        self.logs_dir = workspace_dir / "logs"
        self.events_file = self.logs_dir / "events.jsonl"
        self.state_file = workspace_dir / "state.json"

    def ensure_dirs(self) -> None:
        """Creates the standard workspace directory hierarchy if missing."""
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.input_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    def load(self) -> WorkspaceState:
        """Loads and validates workspace state from state.json."""
        if not self.state_file.exists():
            raise FileNotFoundError(f"State file not found: {self.state_file}")
        data = json.loads(self.state_file.read_text(encoding="utf-8"))
        return WorkspaceState.model_validate(data)

    def save(self, state: WorkspaceState) -> None:
        """Atomically persists WorkspaceState to state.json via a temporary file replacement."""
        self.ensure_dirs()
        state.updated_at = datetime.now(timezone.utc).isoformat()
        tmp_path = self.state_file.with_suffix(".json.tmp")
        tmp_path.write_text(state.model_dump_json(indent=2), encoding="utf-8")
        replace_with_retry(tmp_path, self.state_file)

    def append_event(self, event_type: str, details: Optional[Dict[str, Any]] = None) -> None:
        """Appends a structured UTC-timestamped JSONL event record to logs/events.jsonl."""
        self.ensure_dirs()
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "details": details or {},
        }
        with open(self.events_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")

    def _load_baselines(self) -> Dict[str, str]:
        if not self.baselines_file.is_file():
            return {}
        try:
            return json.loads(self.baselines_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def snapshot_artifacts(self, state: WorkspaceState) -> Dict[str, str]:
        """Hashes artifacts and stores editable Markdown baselines in .snapshots/baselines.json without duplicating files."""
        self.ensure_dirs()
        hashes: Dict[str, str] = {}
        baselines: Dict[str, str] = {}

        if self.artifacts_dir.exists():
            for path in sorted(self.artifacts_dir.iterdir()):
                if path.is_file():
                    hashes[path.name] = compute_sha256(path)
                    # Store diff baselines only for editable gate artifacts (01+ Markdown) so 00_* source files are never duplicated
                    if path.suffix.lower() == ".md" and not path.name.startswith("00_"):
                        baselines[path.name] = path.read_text(encoding="utf-8", errors="replace")

        tmp_base = self.baselines_file.with_suffix(".json.tmp")
        tmp_base.write_text(json.dumps(baselines, indent=2), encoding="utf-8")
        replace_with_retry(tmp_base, self.baselines_file)

        state.artifact_hashes = hashes
        return hashes

    def detect_human_edits(self, state: WorkspaceState) -> List[str]:
        """Compares current artifact SHA-256 hashes against stored snapshot to find human edits."""
        modified: List[str] = []
        if not self.artifacts_dir.exists():
            return modified
        for path in sorted(self.artifacts_dir.iterdir()):
            if not path.is_file():
                continue
            current_hash = compute_sha256(path)
            previous_hash = state.artifact_hashes.get(path.name)
            if previous_hash != current_hash:
                modified.append(path.name)
        return modified

    def compute_edit_diffs(self, state: WorkspaceState) -> Dict[str, str]:
        """Computes line-level unified diffs for all human-modified artifacts against baselines.json."""
        diffs: Dict[str, str] = {}
        baselines = self._load_baselines()
        for filename in self.detect_human_edits(state):
            current_path = self.artifacts_dir / filename
            old_text = baselines.get(filename, "")
            new_text = current_path.read_text(encoding="utf-8", errors="replace") if current_path.exists() else ""
            diffs[filename] = self.compute_unified_diff(old_text, new_text, filename)
        return diffs

    @staticmethod
    def compute_unified_diff(old_text: str, new_text: str, filename: str) -> str:
        """Computes a unified diff between prior and current artifact text."""
        lines = difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"{filename} (snapshot)",
            tofile=f"{filename} (human-edited)",
        )
        return "".join(lines)
