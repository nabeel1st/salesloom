"""Unified Chat Router (/api/chat & /api/chat/abort) with secure file drops & Option A patch extraction."""

from __future__ import annotations

import base64
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.api.deps import (
    ALLOWED_RFP_EXTENSIONS,
    MAX_RFP_PDF_PAGES,
    MAX_RFP_UPLOAD_BYTES,
    ROOT_DIR,
)
from server.api.routes.conversations import append_conversation_messages
from server.core.pipeline import BidPipeline
from engines.rag import KnowledgeSyncService
from server.orchestrator.chat_service import (
    abort_workspace_chat,
    dispatch_workspace_chat,
    extract_patch_proposal,
)
from server.shared.paths import (
    has_allowed_extension,
    sanitize_filename,
    validate_rfp_slug,
    validate_uploaded_file_bytes,
)

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str = ""
    messages: List[Dict[str, Any]] = []
    conversationId: str = "default"
    projectId: Optional[str] = None
    projectTag: Optional[str] = None
    clientMessageId: Optional[str] = None
    attachments: List[Dict[str, Any]] = []


class AbortRequest(BaseModel):
    conversationId: str = "default"


def _ingest_chat_attachments(target_rfp: str, attachments: List[Dict[str, Any]]) -> List[str]:
    """Validates and appends chat-dropped RFP documents into an active workspace + re-indexes RAG."""
    clean_id = validate_rfp_slug(target_rfp)
    ingested_names: List[str] = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        staged: List[Path] = []
        for idx, att in enumerate(attachments):
            if not isinstance(att, dict):
                continue
            raw_b64 = str(att.get("content") or "").strip()
            raw_name = str(att.get("fileName") or att.get("filename") or f"attachment_{idx + 1}").strip()
            if not raw_b64 or not raw_name:
                continue
            ext = Path(raw_name).suffix.lower()
            if ext not in ALLOWED_RFP_EXTENSIONS:
                continue
            try:
                raw_bytes = base64.b64decode(raw_b64, validate=True)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid attachment encoding for '{raw_name}'.") from exc

            if len(raw_bytes) > MAX_RFP_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail=f"Attachment '{raw_name}' exceeds upload size limit.")

            safe_name = sanitize_filename(raw_name)
            has_allowed_extension(safe_name, ALLOWED_RFP_EXTENSIONS)
            tmp_path = Path(tmp_dir) / safe_name
            tmp_path.write_bytes(raw_bytes)
            validate_uploaded_file_bytes(tmp_path, ext=ext, max_pdf_pages=MAX_RFP_PDF_PAGES)
            staged.append(tmp_path)
            ingested_names.append(safe_name)

        if staged:
            pipeline = BidPipeline(root_dir=ROOT_DIR)
            for path in staged:
                try:
                    pipeline.append_input_files(rfp_id=clean_id, input_files=[path])
                except FileExistsError:
                    # Identical file already attached to this workspace; continue answering cleanly
                    pass
            try:
                KnowledgeSyncService(ROOT_DIR).sync_workspace_rfp(clean_id, force=True)
            except Exception:
                pass

    return ingested_names


@router.post("")
def send_chat(body: ChatRequest) -> dict:
    user_text = (body.message or "").strip()
    if not user_text and not body.attachments:
        raise HTTPException(status_code=400, detail="Message content is required.")

    target_rfp = body.projectTag or (body.projectId if body.projectId != "rfp-bid-workspace" else None)
    attached_names: List[str] = []
    if body.attachments and target_rfp:
        try:
            attached_names = _ingest_chat_attachments(target_rfp, body.attachments)
        except HTTPException:
            raise
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    effective_prompt = user_text
    if attached_names:
        prefix = f"[User attached to workspace '{target_rfp}': {', '.join(attached_names)}]\n"
        effective_prompt = prefix + (
            user_text or "Review the newly attached document(s) and summarize how they affect Gate 1 & requirements."
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    user_msg = {
        "id": body.clientMessageId or f"usr_{int(time.time() * 1000)}",
        "role": "user",
        "agent": "user",
        "content": effective_prompt,
        "timestamp": now_iso,
    }

    try:
        raw_reply, source, model, agent_id, token_usage = dispatch_workspace_chat(
            root_dir=ROOT_DIR,
            conversation_id=body.conversationId,
            user_text=effective_prompt,
            target_rfp=target_rfp,
            history=body.messages,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"LLM gateway/provider error: {exc}") from exc

    reply_text, proposed_patch = extract_patch_proposal(raw_reply or "")
    if not reply_text:
        reply_text = "No output returned from assistant."

    assistant_msg: Dict[str, Any] = {
        "id": f"ast_{int(time.time() * 1000)}",
        "role": "assistant",
        "agent": agent_id,
        "agentLabel": agent_id,
        "content": reply_text,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if proposed_patch:
        assistant_msg["proposedPatch"] = proposed_patch

    title_hint = (user_text or ", ".join(attached_names))[:52]
    if len(user_text or ", ".join(attached_names)) > 52:
        title_hint += "..."

    append_conversation_messages(
        conv_id=body.conversationId,
        new_messages=[user_msg, assistant_msg],
        project_tag=target_rfp,
        title=title_hint or "Bid Workspace Chat",
    )

    payload: Dict[str, Any] = {
        "reply": reply_text,
        "source": source,
        "model": model,
        "timestamp": assistant_msg["timestamp"],
        "conversationId": body.conversationId,
    }
    if attached_names:
        payload["attachedFiles"] = attached_names
    if proposed_patch:
        payload["proposedPatch"] = proposed_patch
    if token_usage is not None:
        payload["tokenUsage"] = token_usage
    return payload


@router.post("/abort")
def abort_chat(body: AbortRequest) -> dict:
    abort_workspace_chat(body.conversationId)
    return {"success": True}
