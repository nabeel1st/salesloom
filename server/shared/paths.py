"""Repository root resolution, path traversal guards, and runtime data paths."""

from __future__ import annotations

import ipaddress
import os
import re
import shutil
import socket
import zipfile
from pathlib import Path
from typing import Optional, Set
from urllib.parse import urlparse

_RFP_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._ -]")


def validate_rfp_slug(rfp_id: str) -> str:
    """Validates an opportunity/workspace ID slug, blocking path traversal and control characters."""
    clean = (rfp_id or "").strip()
    if not clean or not _RFP_SLUG_RE.match(clean):
        raise ValueError(
            "Invalid rfp_id. Use 1–64 letters, numbers, hyphens, or underscores starting with a letter/digit."
        )
    return clean


def sanitize_filename(filename: str) -> str:
    """Strips directory components and unsafe characters while keeping extension intact."""
    base = Path((filename or "").replace("\\", "/")).name.strip()
    cleaned = _SAFE_NAME_RE.sub("_", base).strip(". ")
    return cleaned or "document.bin"


def validate_uploaded_file_bytes(file_path: Path, ext: str, max_pdf_pages: int = 400) -> None:
    """Verifies file magic bytes, PDF/archive limits, and basic payload safety."""
    low = ext.lower()
    head = file_path.read_bytes()[:16] if file_path.exists() else b""
    if low == ".pdf":
        if not head.startswith(b"%PDF-"):
            raise ValueError(f"Invalid PDF file '{file_path.name}': missing %PDF- header.")
        import pymupdf

        try:
            doc = pymupdf.open(str(file_path))
        except Exception as exc:
            if "password" in str(exc).lower() or "encrypt" in str(exc).lower():
                raise ValueError(f"Encrypted/password-protected PDF '{file_path.name}' cannot be ingested.") from exc
            raise ValueError(f"Invalid or corrupted PDF '{file_path.name}': {exc}") from exc
        try:
            if doc.is_encrypted or doc.needs_pass:
                raise ValueError(f"Encrypted/password-protected PDF '{file_path.name}' cannot be ingested.")
            page_total = len(doc)
        finally:
            doc.close()
        if page_total > max_pdf_pages:
            raise ValueError(
                f"PDF '{file_path.name}' has {page_total} pages (max {max_pdf_pages} pages allowed per file)."
            )
        return

    if low in (".docx", ".xlsx"):
        if not head.startswith(b"PK\x03\x04"):
            raise ValueError(f"Invalid Office archive '{file_path.name}': corrupt or disguised file header.")
        with zipfile.ZipFile(file_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > 2000:
                raise ValueError(f"Archive '{file_path.name}' exceeds maximum member limit (2000).")
            total_uncompressed = sum(max(0, info.file_size) for info in infos)
            if total_uncompressed > 100 * 1024 * 1024:
                raise ValueError(f"Archive '{file_path.name}' uncompressed payload exceeds 100 MB safety cap.")
            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names:
                raise ValueError(f"Invalid {low.upper()} container '{file_path.name}': missing [Content_Types].xml.")
            expected_prefix = "word/" if low == ".docx" else "xl/"
            if not any(n.startswith(expected_prefix) for n in names):
                raise ValueError(f"Invalid {low.upper()} container '{file_path.name}': missing {expected_prefix} content.")
        return

    if low in (".md", ".txt"):
        raw = file_path.read_bytes()
        if b"\x00" in raw:
            raise ValueError(f"Binary null bytes detected in text file '{file_path.name}'.")
        return


def find_repo_root() -> Path:
    """Resolves repository root via RFP_ENGINE_ROOT env var or marker files."""
    env_root = os.environ.get("RFP_ENGINE_ROOT", "").strip()
    if env_root:
        candidate = Path(env_root).resolve()
        if candidate.is_dir():
            return candidate

    here = Path(__file__).resolve()
    for parent in (here.parent, *here.parents):
        if (parent / "config.yaml").is_file() and (parent / "engines").is_dir():
            return parent
    return here.parent.parent.parent


def is_safe_subpath(base_dir: Path, relative_path: str) -> Path:
    """Resolves `relative_path` strictly inside `base_dir`, raising ValueError/PermissionError on traversal."""
    clean = (relative_path or "").strip().lstrip("/\\")
    if not clean or ".." in Path(clean).parts:
        raise ValueError("Invalid relative file path.")
    base_resolved = base_dir.resolve()
    target = (base_resolved / clean).resolve()
    if not target.is_relative_to(base_resolved):
        raise PermissionError("Access outside permitted directory is forbidden.")
    return target


def has_allowed_extension(filename: str, allowed: Set[str]) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in allowed:
        raise ValueError(f"Unsupported file extension '{ext}'. Allowed: {sorted(allowed)}")
    return ext


def ensure_runtime_data_dir(root_dir: Path) -> Path:
    """Returns gitignored `data/` dir, migrating legacy `server/data/` JSON stores on first access."""
    data_dir = root_dir / "data"
    legacy_dir = root_dir / "server" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    if legacy_dir.is_dir():
        for name in ("users.json", "sessions.json", "user-conversations.json"):
            src = legacy_dir / name
            dst = data_dir / name
            if src.is_file() and not dst.is_file():
                shutil.copy2(src, dst)
    return data_dir


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_external_url(
    raw_url: str,
    *,
    allowed_domains: Optional[Set[str]] = None,
    resolve_dns: bool = True,
) -> str:
    """Validates an external http/https URL against SSRF, embedded credentials, and domain allowlists."""
    cleaned = (raw_url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme '{parsed.scheme}': only http/https allowed.")
    if parsed.username or parsed.password:
        raise ValueError("URLs must not embed plaintext credentials.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("URL is missing a valid hostname.")
    if host in ("localhost",) or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError(f"Blocked internal/local hostname '{host}'.")

    try:
        ip_lit = ipaddress.ip_address(host)
        if _is_disallowed_ip(ip_lit):
            raise ValueError(f"Blocked non-public IP address '{host}'.")
    except ValueError as exc:
        if "Blocked non-public IP" in str(exc):
            raise

    if allowed_domains:
        normalized_allow = {d.strip().lower().lstrip(".") for d in allowed_domains if d.strip()}
        if not any(host == d or host.endswith(f".{d}") for d in normalized_allow):
            raise PermissionError(f"Domain '{host}' is not in the authorized domain allowlist.")

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, None)
        except socket.gaierror as dns_exc:
            raise ValueError(f"Could not resolve hostname '{host}': {dns_exc}") from dns_exc
        for _fam, _type, _proto, _canon, sockaddr in infos:
            addr_str = sockaddr[0].split("%")[0]
            ip_resolved = ipaddress.ip_address(addr_str)
            if _is_disallowed_ip(ip_resolved):
                raise ValueError(f"Hostname '{host}' resolves to blocked non-public IP '{addr_str}'.")

    return cleaned
