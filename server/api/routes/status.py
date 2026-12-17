"""Health & LLM Provider Status Router (/ & /api/status)."""

from __future__ import annotations

import os

from fastapi import APIRouter

from server.api.deps import ROOT_DIR
from server.llm.drivers import check_openclaw_health, is_openclaw_cli_available
from server.llm.groq_client import DEFAULT_GROQ_MODEL, GROQ_API_URL, GroqClient

router = APIRouter(tags=["status"])


@router.get("/")
def root_status() -> dict:
    return {
        "name": "RFP Bid Studio Server",
        "status": "running",
        "health": "/api/status",
        "bids": "/api/bids",
    }


@router.get("/api/status")
def api_status() -> dict:
    llm_mode = (os.environ.get("LLM_MODE", "groq-direct") or "groq-direct").strip().lower()
    tier_profile = (os.environ.get("GROQ_TIER_PROFILE", "developer") or "developer").strip().lower()
    groq = GroqClient(root_dir=ROOT_DIR, model=os.environ.get("GROQ_MODEL", DEFAULT_GROQ_MODEL))
    groq_ready = groq.is_configured()

    gateway_url = os.environ.get("OPENCLAW_GATEWAY_URL", "http://127.0.0.1:18789/v1/chat/completions")
    oc_api_key = os.environ.get("OPENCLAW_API_KEY", "").strip()
    oc_model = os.environ.get("OPENCLAW_MODEL", "openclaw/rfp-qualifier")

    if llm_mode == "openclaw":
        cli_available = is_openclaw_cli_available()
        connected = check_openclaw_health(gateway_url) or cli_available
        return {
            "status": "ok",
            "gateway": {
                "connected": connected,
                "provider": "openclaw",
                "mode": "openclaw",
                "tierProfile": tier_profile,
                "gatewayUrl": gateway_url,
                "model": oc_model,
                "authConfigured": bool(oc_api_key) or cli_available,
                "groqConfigured": groq_ready,
            },
        }

    return {
        "status": "ok",
        "gateway": {
            "connected": groq_ready,
            "provider": "groq",
            "mode": "groq-direct",
            "tierProfile": tier_profile,
            "gatewayUrl": GROQ_API_URL,
            "model": groq.model,
            "authConfigured": groq_ready,
            "groqConfigured": groq_ready,
        },
    }
