"""Shared path safety, extension allowlists, and internal auth dependencies for FastAPI routes."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import Header, HTTPException

from server.shared.paths import (
    ensure_runtime_data_dir,
    find_repo_root,
    has_allowed_extension,
    is_safe_subpath,
    sanitize_filename,
    validate_rfp_slug,
    validate_uploaded_file_bytes,
)

ROOT_DIR = find_repo_root()
DATA_DIR = ensure_runtime_data_dir(ROOT_DIR)
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from server.core.env import load_dotenv_file

load_dotenv_file(ROOT_DIR)

ALLOWED_RFP_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".md", ".txt"}
ALLOWED_TEMPLATE_EXTENSIONS = {".docx"}
ALLOWED_EDIT_EXTENSIONS = {".md"}
MAX_RFP_UPLOAD_MB = max(1, int(os.environ.get("MAX_RFP_UPLOAD_MB", "25") or "25"))
MAX_RFP_UPLOAD_BYTES = MAX_RFP_UPLOAD_MB * 1024 * 1024
MAX_RFP_PDF_PAGES = max(10, int(os.environ.get("MAX_RFP_PDF_PAGES", "400") or "400"))


def stream_upload_to_path(file_obj: Any, dest_path: Path, max_bytes: int = MAX_RFP_UPLOAD_BYTES) -> int:
    """Streams an upload in 64 KB chunks while enforcing a hard byte limit (raises HTTP 413)."""
    written = 0
    with open(dest_path, "wb") as out:
        while True:
            chunk = file_obj.read(65536)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"Uploaded file '{dest_path.name}' exceeds {MAX_RFP_UPLOAD_MB} MB limit.",
                )
            out.write(chunk)
    return written


def resolve_safe_path(base_dir: Path, relative_path: str) -> Path:
    """Resolves relative_path inside base_dir, blocking path traversal."""
    try:
        return is_safe_subpath(base_dir, relative_path)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def validate_extension(filename: str, allowed: set[str]) -> str:
    try:
        return has_allowed_extension(filename, allowed)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def verify_internal_token(x_internal_token: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("INTERNAL_API_TOKEN", "").strip()
    if expected and x_internal_token != expected:
        raise HTTPException(status_code=403, detail="Invalid internal bridge token.")


def require_permission(action: str) -> Callable[..., Dict[str, Any]]:
    """Route dependency: the signed-in user, if their system role may perform `action` (server/core/permissions.yaml)."""

    def check(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
        from server.api.routes.auth import get_optional_user
        from server.core.permissions import is_allowed

        user = get_optional_user(authorization)
        if user is None:
            raise HTTPException(status_code=401, detail="Sign in required.")
        if not is_allowed(user.get("system_role"), action):
            raise HTTPException(status_code=403, detail=f"Your account may not perform '{action}' (admin only).")
        return user

    return check
