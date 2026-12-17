"""Private Portal Authentication Adapters, Isolated Session Storage & Secret Redaction.

Enforces strict Phase 3 security rules:
  - Per-portal isolated session storage (`engines/discovery/data/auth_sessions/<portal_id>/storage_state.json`).
  - Zero cross-portal cookie/session sharing; public portals use plain incognito contexts.
  - Credentials/tokens never appear in logs, DB errors, prompts, API responses, or MCP outputs.
  - Never attempts to bypass CAPTCHA or MFA; surfaces `AUTH_REQUIRED` for authorized user-assisted sessions.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional, Protocol, Set, Tuple
from urllib.parse import urlparse

from engines.discovery.core.schemas import AuthMode, DiscoveryDictionaries, PortalSource, SourceFetchStatus
from server.shared.io import atomic_write_json, read_json_safe
from server.shared.paths import validate_external_url

_SAFE_PORTAL_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_CAPTCHA_MFA_MARKERS = (
    "g-recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "verify you are human",
    "one-time password",
    "verification code",
    "two-factor",
    "mfa",
    "authenticator",
)


class PortalAuthAdapterProtocol(Protocol):
    def __call__(
        self,
        root_dir: Path,
        source: PortalSource,
        creds: Dict[str, Any],
        *,
        allowed_domains: Optional[Set[str]] = None,
        resolve_dns: bool = False,
        timeout_ms: int = 25000,
    ) -> Dict[str, Any]: ...


_AUTH_ADAPTER_REGISTRY: Dict[str, PortalAuthAdapterProtocol] = {}


def register_auth_adapter(name: str, adapter: PortalAuthAdapterProtocol) -> None:
    clean = (name or "").strip().lower()
    if not clean:
        raise ValueError("Auth adapter name cannot be empty.")
    _AUTH_ADAPTER_REGISTRY[clean] = adapter


def get_auth_adapter(name: str) -> PortalAuthAdapterProtocol:
    clean = (name or "").strip().lower()
    if clean not in _AUTH_ADAPTER_REGISTRY:
        raise KeyError(f"Unknown portal auth adapter '{name}'. Registered: {', '.join(sorted(_AUTH_ADAPTER_REGISTRY))}")
    return _AUTH_ADAPTER_REGISTRY[clean]


def list_auth_adapters() -> List[str]:
    return sorted(_AUTH_ADAPTER_REGISTRY)


def _safe_portal_dir_name(portal_id: str) -> str:
    return _SAFE_PORTAL_RE.sub("-", (portal_id or "portal").strip().lower()).strip("-") or "portal"


def resolve_portal_session_dir(root_dir: Path | str, portal_id: str) -> Path:
    base = Path(root_dir).resolve()
    return base / "engines" / "discovery" / "data" / "auth_sessions" / _safe_portal_dir_name(portal_id)


def _credentials_file_path(root_dir: Path | str) -> Path:
    from engines.discovery.core.repository import load_discovery_settings

    base = Path(root_dir).resolve()
    cfg = load_discovery_settings(base)
    rel = cfg.get("files", {}).get("credentials_file") or cfg.get("sources", {}).get("credentials_file") or "engines/discovery/config/credentials.json"
    return (base / str(rel)).resolve()


def resolve_portal_credentials(
    root_dir: Path | str,
    portal_id: str,
    *,
    credential_ref: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Loads optional credentials from env or gitignored `credentials.json`; strictly backend-only."""
    ref_key = (credential_ref or portal_id or "").strip()
    env_prefix = "DISCOVERY_AUTH_" + re.sub(r"[^A-Z0-9]+", "_", ref_key.upper()).strip("_")
    env_user = os.environ.get(f"{env_prefix}_USER", "").strip()
    env_pass = os.environ.get(f"{env_prefix}_PASS", "").strip()
    env_token = os.environ.get(f"{env_prefix}_TOKEN", "").strip()
    if env_user or env_pass or env_token:
        out: Dict[str, Any] = {}
        if env_user:
            out["username"] = env_user
        if env_pass:
            out["password"] = env_pass
        if env_token:
            out["headers"] = {"Authorization": env_token if " " in env_token else f"Bearer {env_token}"}
            out.setdefault("adapter", "header_token")
        return out

    data = read_json_safe(_credentials_file_path(root_dir), default={})
    if not isinstance(data, dict):
        return None
    entry = data.get(ref_key) or (data.get(portal_id) if credential_ref else None)
    if not isinstance(entry, dict):
        return None
    if any(k in entry for k in ("username", "password", "headers", "cookies", "login_url")):
        return dict(entry)
    return None


def collect_secret_values(root_dir: Path | str) -> List[str]:
    """Collects non-empty secret strings from env/credentials for aggressive log/output redaction."""
    secrets: List[str] = []
    for k, v in os.environ.items():
        if k.startswith("DISCOVERY_AUTH_") and v and len(v.strip()) >= 4:
            secrets.append(v.strip())
    data = read_json_safe(_credentials_file_path(root_dir), default={})
    if isinstance(data, dict):
        for entry in data.values():
            if not isinstance(entry, dict):
                continue
            for sk in ("password", "token", "api_key", "secret"):
                val = entry.get(sk)
                if isinstance(val, str) and len(val.strip()) >= 4:
                    secrets.append(val.strip())
            hdrs = entry.get("headers")
            if isinstance(hdrs, dict):
                for hv in hdrs.values():
                    if isinstance(hv, str) and len(hv.strip()) >= 4:
                        secrets.append(hv.strip())
    return sorted(set(secrets), key=len, reverse=True)


def redact_secrets(text: str, *, root_dir: Optional[Path | str] = None, extra_secrets: Optional[List[str]] = None) -> str:
    """Scrubs known credentials, Authorization headers, and cookies from logs or error messages."""
    cleaned = str(text or "")
    pool = list(extra_secrets or [])
    if root_dir is not None:
        pool.extend(collect_secret_values(root_dir))
    for secret in sorted(set(pool), key=len, reverse=True):
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"(?i)(authorization\s*[:=]\s*(?:bearer\s+)?)[^\s,;'\"]+", r"\1[REDACTED]", cleaned)
    cleaned = re.sub(r"(?i)(password|passwd|api[_-]?key|secret|token)\s*[:=]\s*[^\s,;'\"]+", r"\1=[REDACTED]", cleaned)
    cleaned = re.sub(r"(?i)(cookie\s*[:=]\s*)[^\r\n]+", r"\1[REDACTED]", cleaned)
    return cleaned


def load_session_metadata(root_dir: Path | str, portal_id: str) -> Dict[str, Any]:
    sdir = resolve_portal_session_dir(root_dir, portal_id)
    meta = read_json_safe(sdir / "meta.json", default={})
    state_file = sdir / "storage_state.json"
    out = dict(meta) if isinstance(meta, dict) else {}
    out.setdefault("portal_id", portal_id)
    out["has_storage_state"] = state_file.is_file() and state_file.stat().st_size > 2
    out.setdefault("status", "active" if out["has_storage_state"] else "missing")
    return out


def save_session_metadata(root_dir: Path | str, portal_id: str, meta: Dict[str, Any]) -> None:
    sdir = resolve_portal_session_dir(root_dir, portal_id)
    sdir.mkdir(parents=True, exist_ok=True)
    safe_meta = {
        "portal_id": portal_id,
        "status": str(meta.get("status") or "missing"),
        "auth_method": str(meta.get("auth_method") or ""),
        "authenticated_at": meta.get("authenticated_at"),
        "last_error": redact_secrets(str(meta.get("last_error") or ""), root_dir=root_dir)[:300],
    }
    write_fn = atomic_write_json
    write_fn(sdir / "meta.json", safe_meta)


def get_portal_storage_state_path(root_dir: Path | str, portal_id: str) -> Optional[Path]:
    """Returns isolated Playwright `storage_state.json` path only when an active session exists."""
    meta = load_session_metadata(root_dir, portal_id)
    if meta.get("status") == "active" and meta.get("has_storage_state"):
        return resolve_portal_session_dir(root_dir, portal_id) / "storage_state.json"
    return None


def mark_session_status(root_dir: Path | str, portal_id: str, status: str, error: str = "") -> None:
    meta = load_session_metadata(root_dir, portal_id)
    meta["status"] = status
    meta["last_error"] = redact_secrets(error, root_dir=root_dir)[:300]
    save_session_metadata(root_dir, portal_id, meta)


def save_user_assisted_session(
    root_dir: Path | str,
    source: PortalSource,
    *,
    cookies: Optional[List[Dict[str, Any]]] = None,
    storage_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Stores an authorized user-provided browser session strictly inside this portal's isolated directory."""
    allowed = {d.strip().lower() for d in (source.allowed_domains or []) if d.strip()}
    if not allowed:
        host = (urlparse(source.source_url).hostname or "").strip().lower()
        if host:
            allowed = {host}

    normalized_state: Dict[str, Any] = {"cookies": [], "origins": []}
    raw_cookies = list(storage_state.get("cookies") or []) if isinstance(storage_state, dict) else list(cookies or [])
    for c in raw_cookies:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        dom = str(c.get("domain") or "").lstrip(".").lower()
        if dom and allowed and not any(dom == a or dom.endswith(f".{a}") or a.endswith(f".{dom}") for a in allowed):
            raise ValueError(f"Cookie domain '{dom}' is outside allowed domains for '{source.portal_id}'.")
        cookie_entry = {
            "name": str(c["name"]),
            "value": str(c.get("value") or ""),
            "domain": str(c.get("domain") or (next(iter(allowed)) if allowed else "")),
            "path": str(c.get("path") or "/"),
        }
        if c.get("expires") is not None:
            cookie_entry["expires"] = c["expires"]
        normalized_state["cookies"].append(cookie_entry)

    if isinstance(storage_state, dict) and isinstance(storage_state.get("origins"), list):
        normalized_state["origins"] = list(storage_state["origins"])

    if not normalized_state["cookies"] and not normalized_state["origins"]:
        raise ValueError("Provide at least one session cookie or origin storage item.")

    sdir = resolve_portal_session_dir(root_dir, source.portal_id)
    sdir.mkdir(parents=True, exist_ok=True)
    atomic_write_json(sdir / "storage_state.json", normalized_state)
    now_iso = datetime.now(timezone.utc).isoformat()
    save_session_metadata(
        root_dir,
        source.portal_id,
        {"status": "active", "auth_method": "user_assisted", "authenticated_at": now_iso, "last_error": ""},
    )
    return {
        "portal_id": source.portal_id,
        "status": "active",
        "cookie_count": len(normalized_state["cookies"]),
        "authenticated_at": now_iso,
    }


def _has_captcha_or_mfa(html_text: str) -> bool:
    low = (html_text or "")[:12000].lower()
    return any(marker in low for marker in _CAPTCHA_MFA_MARKERS)


def _form_login_adapter(
    root_dir: Path,
    source: PortalSource,
    creds: Dict[str, Any],
    *,
    allowed_domains: Optional[Set[str]] = None,
    resolve_dns: bool = False,
    timeout_ms: int = 25000,
) -> Dict[str, Any]:
    """Performs authorized Playwright form login cleanly while refusing to bypass CAPTCHA/MFA gates."""
    login_url = str(creds.get("login_url") or source.source_url).strip()
    validate_external_url(login_url, allowed_domains=allowed_domains, resolve_dns=resolve_dns)
    user = str(creds.get("username") or "")
    passwd = str(creds.get("password") or "")
    if not user or not passwd:
        mark_session_status(root_dir, source.portal_id, "missing", "Credentials incomplete for form login.")
        return {"status": "auth_required", "reason": "Incomplete portal credentials."}

    from playwright.sync_api import sync_playwright

    sdir = resolve_portal_session_dir(root_dir, source.portal_id)
    sdir.mkdir(parents=True, exist_ok=True)
    state_path = sdir / "storage_state.json"

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(user_agent="Mozilla/5.0 Chrome/130.0.0.0 Safari/537.36")
        page = context.new_page()
        page.set_default_timeout(timeout_ms)
        try:
            page.goto(login_url, wait_until="domcontentloaded", timeout=timeout_ms)
            pre_html = page.content()
            if _has_captcha_or_mfa(pre_html):
                mark_session_status(
                    root_dir,
                    source.portal_id,
                    "requires_user_verification",
                    "CAPTCHA or MFA verification detected on login page; user-assisted session import required.",
                )
                return {
                    "status": "auth_required",
                    "requires_user_verification": True,
                    "reason": "CAPTCHA/MFA gate detected; user-assisted login required.",
                }
            u_sel = str(creds.get("username_selector") or "input[type='email'], input[name*='user' i], input[name*='email' i], input[type='text']")
            p_sel = str(creds.get("password_selector") or "input[type='password']")
            sub_sel = str(creds.get("submit_selector") or "button[type='submit'], input[type='submit']")
            page.locator(u_sel).first.fill(user, timeout=min(timeout_ms, 8000))
            page.locator(p_sel).first.fill(passwd, timeout=min(timeout_ms, 8000))
            page.locator(sub_sel).first.click(timeout=min(timeout_ms, 8000))
            try:
                page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 6000))
            except Exception:
                pass
            post_html = page.content()
            if _has_captcha_or_mfa(post_html):
                mark_session_status(
                    root_dir,
                    source.portal_id,
                    "requires_user_verification",
                    "MFA or CAPTCHA challenge appeared after credential submission.",
                )
                return {
                    "status": "auth_required",
                    "requires_user_verification": True,
                    "reason": "Post-login MFA/CAPTCHA challenge; user-assisted session import required.",
                }
            fail_marker = str(creds.get("failure_marker") or "invalid password").lower()
            if fail_marker and fail_marker in post_html.lower():
                mark_session_status(root_dir, source.portal_id, "auth_failed", "Portal rejected supplied login credentials.")
                return {"status": "auth_required", "reason": "Portal rejected supplied login credentials."}

            context.storage_state(path=str(state_path))
            now_iso = datetime.now(timezone.utc).isoformat()
            save_session_metadata(
                root_dir,
                source.portal_id,
                {"status": "active", "auth_method": "form_login", "authenticated_at": now_iso, "last_error": ""},
            )
            return {"status": "active", "storage_state_path": str(state_path), "authenticated_at": now_iso}
        finally:
            context.close()
            browser.close()


def _header_token_adapter(
    root_dir: Path,
    source: PortalSource,
    creds: Dict[str, Any],
    *,
    allowed_domains: Optional[Set[str]] = None,
    resolve_dns: bool = False,
    timeout_ms: int = 25000,
) -> Dict[str, Any]:
    hdrs = creds.get("headers") if isinstance(creds.get("headers"), dict) else {}
    if not hdrs:
        return {"status": "auth_required", "reason": "No header credentials configured."}
    now_iso = datetime.now(timezone.utc).isoformat()
    save_session_metadata(
        root_dir,
        source.portal_id,
        {"status": "active", "auth_method": "header_token", "authenticated_at": now_iso, "last_error": ""},
    )
    return {"status": "active", "headers": {str(k): str(v) for k, v in hdrs.items()}, "authenticated_at": now_iso}


register_auth_adapter("form_login", _form_login_adapter)
register_auth_adapter("header_token", _header_token_adapter)


def authenticate_portal_session(
    root_dir: Path | str,
    source: PortalSource,
    *,
    allowed_domains: Optional[Set[str]] = None,
    resolve_dns: bool = False,
    timeout_ms: int = 25000,
    adapter_fn: Optional[PortalAuthAdapterProtocol] = None,
) -> Dict[str, Any]:
    """Authenticates an authorized private portal via registered adapter without exposing secrets."""
    base = Path(root_dir).resolve()
    creds = resolve_portal_credentials(base, source.portal_id, credential_ref=source.credential_ref)
    if not creds:
        mark_session_status(base, source.portal_id, "missing", "No configured credentials or user-assisted session.")
        return {"status": "auth_required", "reason": f"Portal '{source.portal_id}' requires credentials or user-assisted session."}

    # If cookies already stored in credentials entry, persist isolated storage_state cleanly
    if isinstance(creds.get("cookies"), list) and creds.get("cookies"):
        return save_user_assisted_session(base, source, cookies=creds["cookies"])

    adapter_name = str(creds.get("adapter") or ("header_token" if isinstance(creds.get("headers"), dict) and not creds.get("password") else "form_login")).strip().lower()
    fn = adapter_fn or get_auth_adapter(adapter_name)
    try:
        return fn(
            base,
            source,
            creds,
            allowed_domains=allowed_domains,
            resolve_dns=resolve_dns,
            timeout_ms=timeout_ms,
        )
    except Exception as exc:
        safe_msg = redact_secrets(str(exc), root_dir=base)
        mark_session_status(base, source.portal_id, "auth_failed", safe_msg)
        return {"status": "auth_required", "reason": safe_msg}


def get_portal_auth_headers_and_state(
    root_dir: Path | str,
    source: PortalSource,
) -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    """Returns `(extra_headers, storage_state_path)` strictly for non-public portals."""
    if source.auth_mode == AuthMode.PUBLIC:
        return None, None
    base = Path(root_dir).resolve()
    creds = resolve_portal_credentials(base, source.portal_id, credential_ref=source.credential_ref) or {}
    hdrs = creds.get("headers") if isinstance(creds.get("headers"), dict) else None
    extra_headers = {str(k): str(v) for k, v in hdrs.items()} if hdrs else None
    state_path = get_portal_storage_state_path(base, source.portal_id)
    return extra_headers, (str(state_path) if state_path is not None else None)
