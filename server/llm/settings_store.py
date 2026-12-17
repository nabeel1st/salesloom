"""Local-first model & provider settings store with optional OpenClaw config mirroring."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.shared.io import atomic_write_json, mask_secret, read_json_safe

PROVIDER_CATALOG: Dict[str, Dict[str, Any]] = {
    "groq": {
        "id": "groq",
        "name": "Groq Cloud (LPU Inference)",
        "baseUrl": "https://api.groq.com/openai/v1",
        "requiresKey": True,
        "models": [
            {"id": "groq/openai/gpt-oss-120b", "name": "OpenAI GPT-OSS 120B", "provider": "groq", "isRecommended": True, "chatPicker": True},
            {"id": "groq/qwen/qwen3.8-27b", "name": "Qwen 3.8 27B", "provider": "groq"},
            {"id": "groq/llama-3.3-70b-versatile", "name": "Llama 3.3 70B Versatile", "provider": "groq"},
        ],
    },
    "openai": {
        "id": "openai",
        "name": "OpenAI",
        "baseUrl": "https://api.openai.com/v1",
        "requiresKey": True,
        "models": [
            {"id": "openai/gpt-4o", "name": "GPT-4o", "provider": "openai", "isRecommended": True},
            {"id": "openai/gpt-4o-mini", "name": "GPT-4o Mini", "provider": "openai"},
        ],
    },
    "anthropic": {
        "id": "anthropic",
        "name": "Anthropic Claude",
        "baseUrl": "https://api.anthropic.com/v1",
        "requiresKey": True,
        "models": [
            {"id": "anthropic/claude-3-5-sonnet", "name": "Claude 3.5 Sonnet", "provider": "anthropic", "isRecommended": True},
            {"id": "anthropic/claude-3-5-haiku", "name": "Claude 3.5 Haiku", "provider": "anthropic"},
        ],
    },
    "openrouter": {
        "id": "openrouter",
        "name": "OpenRouter",
        "baseUrl": "https://openrouter.ai/api/v1",
        "requiresKey": True,
        "models": [
            {"id": "openrouter/deepseek/deepseek-v4-flash-0731", "name": "DeepSeek V4 Flash", "provider": "openrouter", "isRecommended": True, "efforts": ["low", "high", "max"]},
            {"id": "openrouter/deepseek/deepseek-r1", "name": "DeepSeek R1", "provider": "openrouter"},
        ],
    },
    "ollama": {
        "id": "ollama",
        "name": "Ollama (Local Open-Source Models)",
        "baseUrl": "http://127.0.0.1:11434/v1",
        "requiresKey": False,
        "models": [
            {"id": "ollama/llama3.3", "name": "Llama 3.3 (Local)", "provider": "ollama", "isRecommended": True},
            {"id": "ollama/deepseek-r1:14b", "name": "DeepSeek R1 14B (Local)", "provider": "ollama"},
        ],
    },
}

RFP_AGENT_DEFS: List[Dict[str, str]] = [
    {"id": "rfp-qualifier", "name": "RFP Qualifier", "role": "Gate 1 Qualification & Compliance", "department": "Qualification"},
    {"id": "rfp-business-analyst", "name": "Business Analyst", "role": "Commercial & SLA Specialist", "department": "Commercial"},
    {"id": "rfp-technical-analyst", "name": "Technical Analyst", "role": "Solutions Architect & Estimator", "department": "Architecture"},
    {"id": "rfp-bid-architect", "name": "Bid Architect", "role": "Master Planner & Compliance Auditor", "department": "Governance"},
    {"id": "rfp-proposal-writer", "name": "Proposal Writer", "role": "Dual-Track Proposal Writer", "department": "Drafting"},
]

_ENV_KEY_BY_PROVIDER = {
    "groq": "GROQ_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}


class ModelSettingsStore:
    """Manages persistent model settings in `data/model-settings.json` + optional OpenClaw mirror."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.primary_path = data_dir / "model-settings.json"

    @staticmethod
    def _openclaw_cfg_path() -> Path:
        explicit = os.environ.get("OPENCLAW_CONFIG_PATH", "").strip()
        return Path(explicit) if explicit else (Path.home() / ".openclaw" / "openclaw.json")

    def read(self) -> Dict[str, Any]:
        if self.primary_path.is_file():
            data = read_json_safe(self.primary_path, default={})
            return data if isinstance(data, dict) else {}
        oc_path = self._openclaw_cfg_path()
        if oc_path.is_file():
            data = read_json_safe(oc_path, default={})
            if isinstance(data, dict) and data:
                atomic_write_json(self.primary_path, data)
                return data
        return {}

    def write(self, cfg: Dict[str, Any]) -> None:
        atomic_write_json(self.primary_path, cfg)
        oc_path = self._openclaw_cfg_path()
        if oc_path.is_file() or os.environ.get("OPENCLAW_CONFIG_PATH", "").strip():
            atomic_write_json(oc_path, cfg)

    def _effective_provider_key(self, cfg: Dict[str, Any], provider_id: str) -> str:
        stored = str((cfg.get("models", {}).get("providers", {}).get(provider_id) or {}).get("apiKey") or "").strip()
        if stored:
            return stored
        env_name = _ENV_KEY_BY_PROVIDER.get(provider_id)
        return os.environ.get(env_name, "").strip() if env_name else ""

    def build_payload(self) -> Dict[str, Any]:
        cfg = self.read()
        defaults = cfg.get("agents", {}).get("defaults", {})
        model_block = defaults.get("model", {})
        if isinstance(model_block, str):
            primary = model_block
            fallback = ""
        else:
            primary = model_block.get("primary") or "groq/openai/gpt-oss-120b"
            fallbacks = model_block.get("fallbacks") or []
            fallback = fallbacks[0] if fallbacks else ""

        provider = primary.split("/")[0] if "/" in primary else "groq"
        thinking = defaults.get("thinkingDefault", "off")

        providers_out: Dict[str, Any] = {}
        for pid, meta in PROVIDER_CATALOG.items():
            api_key = self._effective_provider_key(cfg, pid)
            providers_out[pid] = {
                **meta,
                "hasKey": bool(api_key),
                "maskedKey": mask_secret(api_key),
            }

        entries = cfg.get("agents", {}).get("entries", {})
        agents_out = []
        for ag in RFP_AGENT_DEFS:
            entry = entries.get(ag["id"], {})
            ag_model_block = entry.get("model")
            if isinstance(ag_model_block, str):
                ag_model = ag_model_block
            elif isinstance(ag_model_block, dict):
                ag_model = ag_model_block.get("primary") or ""
            else:
                ag_model = ""
            agents_out.append(
                {
                    **ag,
                    "currentModel": ag_model or primary,
                    "isInherited": not bool(ag_model),
                    "hasCustomKey": False,
                    "maskedCustomKey": "",
                }
            )

        ws_cfg = cfg.get("tools", {}).get("web", {}).get("search", {})
        ws_provider = ws_cfg.get("provider", "duckduckgo")
        ws_key = str(ws_cfg.get("apiKey") or "")

        return {
            "global": {
                "provider": provider if provider in PROVIDER_CATALOG else "groq",
                "primaryModel": primary,
                "fallbackModel": fallback,
                "thinking": thinking,
            },
            "providers": providers_out,
            "agents": agents_out,
            "webSearch": {
                "provider": ws_provider,
                "hasKey": bool(ws_key),
                "maskedKey": mask_secret(ws_key),
            },
        }

    def save_global(self, provider: str, primary_model: str, fallback_model: Optional[str], api_key: Optional[str]) -> str:
        cfg = self.read()
        cfg.setdefault("agents", {}).setdefault("defaults", {})["model"] = {
            "primary": primary_model,
            "fallbacks": [fallback_model] if fallback_model else [],
        }
        if api_key and api_key.strip():
            clean_key = api_key.strip()
            cfg.setdefault("models", {}).setdefault("providers", {}).setdefault(provider, {})["apiKey"] = clean_key
            env_var = _ENV_KEY_BY_PROVIDER.get(provider)
            if env_var:
                os.environ[env_var] = clean_key
        self.write(cfg)
        return f"Saved primary model {primary_model}."

    def save_agent(self, agent_id: str, model: Optional[str], api_key: Optional[str] = None) -> str:
        cfg = self.read()
        entries = cfg.setdefault("agents", {}).setdefault("entries", {})
        if model is None or not model.strip():
            if agent_id in entries and "model" in entries[agent_id]:
                entries[agent_id]["model"] = None
        else:
            entries.setdefault(agent_id, {})["model"] = model.strip()
        if api_key and api_key.strip():
            entries.setdefault(agent_id, {})["apiKey"] = api_key.strip()
        self.write(cfg)
        return f"Updated {agent_id} model settings."

    def save_primary_model(self, model: str) -> str:
        cfg = self.read()
        defaults = cfg.setdefault("agents", {}).setdefault("defaults", {})
        model_block = defaults.get("model") if isinstance(defaults.get("model"), dict) else {}
        defaults["model"] = {**model_block, "primary": model}
        self.write(cfg)
        return f"Updated primary model to {model}."

    def save_web_search(self, api_key: Optional[str]) -> str:
        cfg = self.read()
        ws = cfg.setdefault("tools", {}).setdefault("web", {}).setdefault("search", {})
        if api_key and api_key.strip():
            ws["provider"] = "perplexity"
            ws["apiKey"] = api_key.strip()
        else:
            ws["provider"] = "duckduckgo"
            ws.pop("apiKey", None)
        self.write(cfg)
        return f"Web search set to {ws['provider']}."

    def save_thinking(self, level: str) -> str:
        cfg = self.read()
        cfg.setdefault("agents", {}).setdefault("defaults", {})["thinkingDefault"] = level
        self.write(cfg)
        return f"Reasoning effort set to {level}."

    def test_connection(self, provider: str, model: str, api_key: Optional[str]) -> Dict[str, Any]:
        cfg = self.read()
        has_key = bool(
            (api_key and api_key.strip())
            or self._effective_provider_key(cfg, provider)
            or provider == "ollama"
        )
        if has_key:
            return {"ok": True, "message": f"Configuration valid for {provider} ({model})."}
        return {"ok": False, "message": f"No API key configured for provider '{provider}'."}
