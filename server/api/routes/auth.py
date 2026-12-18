"""Authentication Domain Router (/api/auth) backed by atomic JSON store."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from server.api.deps import DATA_DIR
from server.shared.io import atomic_write_json, read_json_safe

router = APIRouter(prefix="/api/auth", tags=["auth"])

USERS_FILE = DATA_DIR / "users.json"
SESSIONS_FILE = DATA_DIR / "sessions.json"


def _atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_json(path, data)


def hash_password(password: str, salt: str) -> str:
    """Matches Node pbkdf2Sync(password, salt, 10000, 64, 'sha512') for seamless user migration."""
    return hashlib.pbkdf2_hmac(
        "sha512",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        10000,
        dklen=64,
    ).hex()


def _load_users() -> List[Dict[str, Any]]:
    if not USERS_FILE.is_file():
        salt = secrets.token_hex(16)
        demo = {
            "id": "usr_demo_1",
            "name": "Alex Morgan",
            "email": "demo@office.ai",
            "salt": salt,
            "passwordHash": hash_password("password123", salt),
            "role": "Bid Lead",
            "createdAt": datetime.now(timezone.utc).isoformat(),
        }
        _atomic_write_json(USERS_FILE, [demo])
        return [demo]
    data = read_json_safe(USERS_FILE, default=[])
    return data if isinstance(data, list) else []


def _load_sessions() -> List[Dict[str, Any]]:
    now_ms = int(time.time() * 1000)
    sessions = read_json_safe(SESSIONS_FILE, default=[])
    if not isinstance(sessions, list):
        return []
    return [s for s in sessions if s.get("expiresAt", 0) > now_ms]


def _public_user(user: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "role": user.get("role", "Bid Lead"),
        "systemRole": user.get("system_role"),
        "createdAt": user.get("createdAt", ""),
    }


def _extract_bearer(authorization: Optional[str]) -> str:
    raw = (authorization or "").strip()
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    return ""


def get_optional_user(authorization: Optional[str]) -> Optional[Dict[str, Any]]:
    token = _extract_bearer(authorization)
    if not token:
        return None
    sessions = _load_sessions()
    match = next((s for s in sessions if s.get("token") == token), None)
    if not match:
        return None
    users = _load_users()
    return next((u for u in users if u.get("id") == match.get("userId")), None)


class LoginRequest(BaseModel):
    email: str = ""
    password: str = ""


class SignupRequest(BaseModel):
    name: str = ""
    email: str = ""
    password: str = ""


@router.post("/login")
def login(body: LoginRequest) -> dict:
    email = body.email.strip().lower()
    if not email or not body.password:
        raise HTTPException(status_code=400, detail="Email and password are required.")

    users = _load_users()
    user = next((u for u in users if str(u.get("email", "")).lower() == email), None)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    expected_hash = hash_password(body.password, str(user.get("salt", "")))
    if not hmac.compare_digest(expected_hash, str(user.get("passwordHash", ""))):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    token = secrets.token_hex(32)
    now_ms = int(time.time() * 1000)
    sessions = _load_sessions()
    sessions.append(
        {
            "token": token,
            "userId": user["id"],
            "createdAt": now_ms,
            "expiresAt": now_ms + 7 * 24 * 60 * 60 * 1000,
        }
    )
    _atomic_write_json(SESSIONS_FILE, sessions)
    return {"token": token, "user": _public_user(user)}


@router.post("/signup", status_code=201)
def signup(body: SignupRequest) -> dict:
    name = body.name.strip()
    email = body.email.strip().lower()
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Please provide a valid name (at least 2 characters).")
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Please provide a valid email address.")
    if len(body.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters long.")

    users = _load_users()
    if any(str(u.get("email", "")).lower() == email for u in users):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    salt = secrets.token_hex(16)
    new_user = {
        "id": f"usr_{int(time.time() * 1000)}_{secrets.token_hex(4)}",
        "name": name,
        "email": email,
        "salt": salt,
        "passwordHash": hash_password(body.password, salt),
        "role": "Bid Lead",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    users.append(new_user)
    _atomic_write_json(USERS_FILE, users)

    token = secrets.token_hex(32)
    now_ms = int(time.time() * 1000)
    sessions = _load_sessions()
    sessions.append(
        {
            "token": token,
            "userId": new_user["id"],
            "createdAt": now_ms,
            "expiresAt": now_ms + 7 * 24 * 60 * 60 * 1000,
        }
    )
    _atomic_write_json(SESSIONS_FILE, sessions)
    return {"token": token, "user": _public_user(new_user)}


@router.get("/me")
def me(authorization: Optional[str] = Header(default=None)) -> dict:
    user = get_optional_user(authorization)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated or session expired.")
    return {"user": _public_user(user)}


@router.post("/logout")
def logout(authorization: Optional[str] = Header(default=None)) -> dict:
    token = _extract_bearer(authorization)
    if token:
        sessions = [s for s in _load_sessions() if s.get("token") != token]
        _atomic_write_json(SESSIONS_FILE, sessions)
    return {"success": True}
