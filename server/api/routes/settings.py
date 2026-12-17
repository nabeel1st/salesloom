"""Model & Provider Configuration Router (/api/settings/models)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

from server.api.deps import DATA_DIR
from server.llm.settings_store import ModelSettingsStore

router = APIRouter(prefix="/api/settings/models", tags=["settings"])
_STORE = ModelSettingsStore(DATA_DIR)


class GlobalSettingsRequest(BaseModel):
    provider: str
    primaryModel: str
    fallbackModel: Optional[str] = None
    apiKey: Optional[str] = None


class AgentOverrideRequest(BaseModel):
    agentId: str
    model: Optional[str] = None
    apiKey: Optional[str] = None


class PrimaryModelRequest(BaseModel):
    model: str


class WebSearchRequest(BaseModel):
    apiKey: Optional[str] = None


class ThinkingRequest(BaseModel):
    level: str = "off"


class TestConnectionRequest(BaseModel):
    provider: str
    model: str
    apiKey: Optional[str] = None


@router.get("")
def get_model_settings() -> dict:
    return {"success": True, "data": _STORE.build_payload()}


@router.get("/reload-status")
def reload_status() -> dict:
    return {
        "reloadId": None,
        "status": "applied",
        "message": "Model configuration is synced and active.",
        "startedAt": None,
        "finishedAt": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/global")
def save_global_settings(body: GlobalSettingsRequest) -> dict:
    msg = _STORE.save_global(body.provider, body.primaryModel, body.fallbackModel, body.apiKey)
    return {"success": True, "status": "applied", "message": msg}


@router.post("/agent")
def save_agent_settings(body: AgentOverrideRequest) -> dict:
    msg = _STORE.save_agent(body.agentId, body.model, body.apiKey)
    return {"success": True, "status": "applied", "message": msg}


@router.post("/primary")
def save_primary_model(body: PrimaryModelRequest) -> dict:
    msg = _STORE.save_primary_model(body.model)
    return {"success": True, "status": "applied", "message": msg}


@router.post("/web-search")
def save_web_search(body: WebSearchRequest) -> dict:
    msg = _STORE.save_web_search(body.apiKey)
    return {"success": True, "status": "applied", "message": msg}


@router.post("/thinking")
def save_thinking(body: ThinkingRequest) -> dict:
    msg = _STORE.save_thinking(body.level)
    return {"success": True, "status": "applied", "message": msg}


@router.post("/test-connection")
def test_connection(body: TestConnectionRequest) -> dict:
    return _STORE.test_connection(body.provider, body.model, body.apiKey)
