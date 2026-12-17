"""Conversations & Workflow Telemetry Router (/api/conversations & /api/workflow-status)."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header
from pydantic import BaseModel

from server.api.deps import DATA_DIR, ROOT_DIR
from server.api.routes.auth import get_optional_user
from server.shared.io import atomic_write_json, read_json_safe

router = APIRouter(prefix="/api", tags=["conversations"])

CONV_FILE = DATA_DIR / "user-conversations.json"


def _load_store() -> List[Dict[str, Any]]:
    data = read_json_safe(CONV_FILE, default=[])
    return data if isinstance(data, list) else []


def _save_store(entries: List[Dict[str, Any]]) -> None:
    atomic_write_json(CONV_FILE, entries)


def get_conversation_by_id(conv_id: str) -> Optional[Dict[str, Any]]:
    for entry in _load_store():
        if entry.get("conversationId") == conv_id or entry.get("id") == conv_id:
            return entry
    return None


def upsert_conversation(record: Dict[str, Any]) -> Dict[str, Any]:
    entries = _load_store()
    conv_id = record.get("conversationId") or record.get("id")
    idx = next(
        (i for i, e in enumerate(entries) if e.get("conversationId") == conv_id or e.get("id") == conv_id),
        None,
    )
    if idx is None:
        entries.insert(0, record)
    else:
        entries[idx] = {**entries[idx], **record}
    _save_store(entries)
    return entries[0] if idx is None else entries[idx]


def append_conversation_messages(
    conv_id: str,
    new_messages: List[Dict[str, Any]],
    project_tag: Optional[str] = None,
    title: Optional[str] = None,
) -> Dict[str, Any]:
    existing = get_conversation_by_id(conv_id) or {
        "id": conv_id,
        "conversationId": conv_id,
        "projectId": project_tag or "rfp-bid-workspace",
        "projectTag": project_tag,
        "title": title or "New Bid Conversation",
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "messages": [],
    }
    if project_tag and not existing.get("projectTag"):
        existing["projectTag"] = project_tag
        existing["projectId"] = project_tag
    if title and existing.get("title") in (None, "", "New Conversation", "New Bid Conversation"):
        existing["title"] = title
    msgs = list(existing.get("messages") or [])
    msgs.extend(new_messages)
    existing["messages"] = msgs
    existing["updatedAt"] = datetime.now(timezone.utc).isoformat()
    return upsert_conversation(existing)


class CreateConversationRequest(BaseModel):
    projectId: Optional[str] = None
    id: Optional[str] = None


@router.get("/conversations/sessions")
def list_sessions(authorization: Optional[str] = Header(default=None)) -> dict:
    user = get_optional_user(authorization)
    entries = _load_store()
    if user:
        user_id = user["id"]
        entries = [e for e in entries if not e.get("userId") or e.get("userId") == user_id]

    sessions = []
    for entry in entries:
        conv_id = entry.get("conversationId") or entry.get("id")
        if not conv_id:
            continue
        sessions.append(
            {
                "id": conv_id,
                "sessionId": conv_id,
                "title": entry.get("title") or "Bid Workspace Session",
                "projectId": entry.get("projectId") or "rfp-bid-workspace",
                "projectTag": entry.get("projectTag"),
                "createdAt": entry.get("createdAt"),
                "updatedAt": entry.get("updatedAt") or entry.get("createdAt"),
                "messages": entry.get("messages") or [],
            }
        )
    return {"sessions": sessions}


@router.post("/conversations")
def create_conversation(
    body: CreateConversationRequest,
    authorization: Optional[str] = Header(default=None),
) -> dict:
    user = get_optional_user(authorization)
    conv_id = body.id or f"conv_{int(time.time() * 1000)}"
    record = {
        "id": conv_id,
        "conversationId": conv_id,
        "userId": user["id"] if user else None,
        "projectId": body.projectId or "rfp-bid-workspace",
        "projectTag": body.projectId,
        "title": "New Bid Conversation",
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "messages": [],
    }
    saved = upsert_conversation(record)
    return {"session": saved}


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: str) -> dict:
    entries = [
        e for e in _load_store() if e.get("conversationId") != conv_id and e.get("id") != conv_id
    ]
    _save_store(entries)
    return {"success": True}


@router.get("/conversations/{conv_id}/live-activity")
def live_activity(conv_id: str) -> dict:
    return {
        "conversationId": conv_id,
        "status": "idle",
        "activeAgent": None,
        "latestAction": None,
        "latestThinking": None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/workflow-status/{conv_id}")
def workflow_status(conv_id: str) -> dict:
    conv = get_conversation_by_id(conv_id)
    project_tag = conv.get("projectTag") if conv else None
    stages: Dict[str, str] = {}
    if project_tag:
        state_file = ROOT_DIR / "workspaces" / str(project_tag) / "state.json"
        if state_file.is_file():
            try:
                raw = json.loads(state_file.read_text(encoding="utf-8"))
                for stage_id, info in (raw.get("stage_runs") or {}).items():
                    st = str(info.get("status", "")).upper()
                    if st == "COMPLETED":
                        stages[stage_id] = "done"
                    elif st == "RUNNING":
                        stages[stage_id] = "working"
                    elif st == "AWAITING_GATE":
                        stages[stage_id] = "pending_approval"
                    elif st == "FAILED":
                        stages[stage_id] = "failed"
            except Exception:
                pass
    return {
        "conversationId": conv_id,
        "stages": stages,
        "pendingApproval": None,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
