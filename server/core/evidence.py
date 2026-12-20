"""Per-requirement human evidence submission and SHA-256 manifest tracking (API-ready)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List


def compute_file_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class EvidenceVault:
    """Manages human-uploaded supporting evidence files inside workspaces/<rfp_id>/evidence/."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.evidence_dir = workspace_dir / "evidence"
        self.manifest_path = self.evidence_dir / "manifest.json"

    def list_evidence(self) -> List[Dict[str, Any]]:
        if not self.manifest_path.is_file():
            return []
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def submit_evidence(
        self,
        req_id: str,
        src_file: Path,
        submitter: str,
        note: str = "",
    ) -> Dict[str, Any]:
        if not req_id or not req_id.strip():
            raise ValueError("Requirement ID (req_id) is required.")
        if not submitter or not submitter.strip():
            raise ValueError("Submitter name is required.")
        src = Path(src_file).resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Evidence file not found: {src_file}")

        self.evidence_dir.mkdir(parents=True, exist_ok=True)

        dest = self.evidence_dir / src.name
        suffix = 1
        while dest.exists():
            dest = self.evidence_dir / f"{src.stem}_{suffix}{src.suffix}"
            suffix += 1

        shutil.copy2(src, dest)
        file_hash = compute_file_sha256(dest)

        manifest = self.list_evidence()
        for existing in manifest:
            if existing.get("requirement_id") == req_id and existing.get("sha256") == file_hash:
                return existing

        entry: Dict[str, Any] = {
            "requirement_id": req_id.strip(),
            "file_path": str(dest.relative_to(self.workspace_dir)).replace("\\", "/"),
            "original_filename": src.name,
            "submitter": submitter.strip(),
            "note": note.strip(),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sha256": file_hash,
            "status": "SUBMITTED",
        }
        manifest.append(entry)

        tmp_path = self.manifest_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        from server.shared.io import replace_with_retry

        replace_with_retry(tmp_path, self.manifest_path)
        return entry
