"""Direct Groq Cloud Chat Completions client standardized on openai/gpt-oss-120b."""

from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from server.core.env import load_dotenv_file

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_VISION_MODEL = "qwen/qwen3.6-27b"


def resolve_groq_model(root_dir: Path, role: str = "default_model", fallback: str = DEFAULT_GROQ_MODEL) -> str:
    """Reads configured Groq model for a pipeline role from root config.yaml."""
    cfg_path = root_dir / "config.yaml"
    if cfg_path.is_file():
        try:
            import yaml

            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8", errors="replace")) or {}
            llm_cfg = cfg.get("llm") or {}
            models_map = llm_cfg.get("models") or {}
            modules_map = llm_cfg.get("modules") or {}
            chosen = str(models_map.get(role) or modules_map.get(role) or llm_cfg.get(role) or llm_cfg.get("default_model") or "").strip()
            if chosen:
                return chosen[len("groq/") :] if chosen.startswith("groq/") else chosen
        except Exception:
            pass
    return fallback


def estimate_tokens(text: str) -> int:
    """Fast character-based token estimate (~4 chars per token)."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def split_text_chunks(text: str, max_chunk_tokens: int = 5500) -> List[str]:
    """Splits long Markdown documents at heading/paragraph boundaries within a token budget."""
    if estimate_tokens(text) <= max_chunk_tokens:
        return [text]

    max_chars = max(1000, max_chunk_tokens * 4)
    blocks = re.split(r"(?m)(?=^#{1,4}\s+)", text)
    chunks: List[str] = []
    current = ""

    for block in blocks:
        if not block.strip():
            continue
        if len(block) > max_chars:
            # Further split oversized single section by lines
            lines = block.splitlines(keepends=True)
            for line in lines:
                if len(current) + len(line) > max_chars and current:
                    chunks.append(current.strip())
                    current = ""
                current += line
        elif len(current) + len(block) > max_chars and current:
            chunks.append(current.strip())
            current = block
        else:
            current += block

    if current.strip():
        chunks.append(current.strip())
    return chunks or [text[:max_chars]]


def _parse_reset_seconds(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    val = value.strip().lower()
    if val.endswith("ms"):
        try:
            return max(0.5, float(val[:-2]) / 1000.0)
        except ValueError:
            return None
    if val.endswith("s"):
        val = val[:-1]
    try:
        return max(0.5, float(val))
    except ValueError:
        return None


def salvage_json(text: str) -> Optional[str]:
    """Returns the JSON object inside model text (bare, fenced, or with prose around it), or None."""
    cleaned = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.S)
    candidates = [cleaned] + ([fenced.group(1).strip()] if fenced else [])
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if 0 <= start < end:
        candidates.append(cleaned[start:end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(parsed, (dict, list)):
            return json.dumps(parsed, ensure_ascii=False)
    return None


def _failed_generation(err_body: str) -> Optional[str]:
    """Groq answers 400 json_validate_failed when its JSON mode rejects the output; the text is in failed_generation."""
    try:
        error = (json.loads(err_body) or {}).get("error") or {}
    except (json.JSONDecodeError, ValueError, AttributeError):
        return None
    if error.get("code") != "json_validate_failed":
        return None
    return str(error.get("failed_generation") or "")


@dataclass
class GroqCompletion:
    content: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    retries: int = 0
    reasoning: str = ""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)


class GroqClient:
    """Groq Cloud REST client strictly locked to openai/gpt-oss-120b with 429 retry backoff."""

    def __init__(
        self,
        root_dir: Path,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout_seconds: int = 180,
        max_retries: int = 4,
        transport_fn: Optional[Callable[[urllib.request.Request, int], Dict[str, Any]]] = None,
    ) -> None:
        self.root_dir = root_dir
        load_dotenv_file(root_dir)
        self.api_key = (api_key if api_key is not None else os.environ.get("GROQ_API_KEY", "")).strip()
        raw_model = (model or os.environ.get("GROQ_MODEL", DEFAULT_GROQ_MODEL)).strip()
        if raw_model.startswith("groq/"):
            raw_model = raw_model[len("groq/") :]
        self.model = raw_model or DEFAULT_GROQ_MODEL
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._transport_fn = transport_fn

    def is_configured(self) -> bool:
        return bool(self.api_key and not self.api_key.lower().startswith("paste_"))

    def _default_transport(self, req: urllib.request.Request, timeout: int) -> Dict[str, Any]:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    def complete(
        self,
        messages: List[Dict[str, Any]],
        temperature: float = 0.1,
        max_tokens: int = 4096,
        json_mode: bool = False,
        reasoning_effort: Optional[str] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
        model_override: Optional[str] = None,
    ) -> GroqCompletion:
        if not self.is_configured():
            raise RuntimeError(
                "GROQ_API_KEY is not configured. Paste your key into .env (GROQ_API_KEY=...) and retry."
            )

        active_model = (model_override or self.model).strip()
        if active_model.startswith("groq/"):
            active_model = active_model[len("groq/") :]

        payload: Dict[str, Any] = {
            "model": active_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
            payload["reasoning_format"] = "parsed"
        elif reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
            payload["reasoning_format"] = "parsed"

        body_bytes = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "rfp-bid-engine/2.0",
        }

        retries = 0
        start_time = time.monotonic()
        transport = self._transport_fn or self._default_transport

        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(GROQ_API_URL, data=body_bytes, headers=headers, method="POST")
            try:
                data = transport(req, self.timeout_seconds)
                elapsed_ms = int((time.monotonic() - start_time) * 1000)
                choices = data.get("choices") or []
                if not choices:
                    raise RuntimeError(f"Groq API returned empty choices for {self.model}: {data}")
                msg = choices[0].get("message") or {}
                content = str(msg.get("content") or "").strip()
                if json_mode and "response_format" not in payload:  # plain-mode retry: keep only the JSON
                    content = salvage_json(content) or content
                reasoning = str(msg.get("reasoning") or "").strip()
                raw_tool_calls = msg.get("tool_calls") or []
                tool_calls = [tc for tc in raw_tool_calls if isinstance(tc, dict)]
                usage = data.get("usage") or {}
                return GroqCompletion(
                    content=content,
                    model=str(data.get("model") or self.model),
                    prompt_tokens=int(usage.get("prompt_tokens") or 0),
                    completion_tokens=int(usage.get("completion_tokens") or 0),
                    total_tokens=int(usage.get("total_tokens") or 0),
                    latency_ms=elapsed_ms,
                    retries=retries,
                    reasoning=reasoning,
                    tool_calls=tool_calls,
                )
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else str(exc)
                failed = _failed_generation(err_body) if exc.code == 400 and json_mode else None
                if failed is not None:
                    recovered = salvage_json(failed)
                    if recovered:  # the validator was stricter than needed: the output parses
                        return GroqCompletion(content=recovered, model=active_model, retries=retries,
                                              latency_ms=int((time.monotonic() - start_time) * 1000))
                    if attempt < self.max_retries and "response_format" in payload:
                        # Retry once without Groq's strict JSON mode; the prompt still asks for JSON and the reply is
                        # reduced to its JSON object above. Callers parse and validate it as before.
                        retries += 1
                        payload.pop("response_format", None)
                        body_bytes = json.dumps(payload).encode("utf-8")
                        continue
                if exc.code in (429, 502, 503, 504) and attempt < self.max_retries:
                    retries += 1
                    retry_after = _parse_reset_seconds(
                        exc.headers.get("Retry-After") if exc.headers else None
                    ) or _parse_reset_seconds(
                        exc.headers.get("x-ratelimit-reset-tokens") if exc.headers else None
                    )
                    wait_s = retry_after if retry_after is not None else min(30.0, 2.0**attempt * 2.0)
                    time.sleep(wait_s)
                    continue
                raise RuntimeError(f"Groq API HTTP {exc.code}: {err_body}") from exc
            except urllib.error.URLError as exc:
                if attempt < self.max_retries:
                    retries += 1
                    time.sleep(min(15.0, 1.5 * (attempt + 1)))
                    continue
                raise RuntimeError(f"Groq API network error: {exc.reason}") from exc

        raise RuntimeError("Groq API call exhausted retry budget.")

    def complete_vision_pages(
        self,
        page_images: List[tuple[int, bytes]],
        system_prompt: str,
        user_prompt_prefix: str = "",
        model: Optional[str] = None,
        max_images_per_request: int = 3,
        temperature: float = 0.0,
        max_tokens: int = 4096,
    ) -> Dict[str, Any]:
        """Transcribes PNG page batches via a Groq Vision model respecting the 3-image/request cap."""
        if not page_images:
            return {"batch_texts": [], "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "latency_ms": 0}

        batch_size = max(1, min(3, int(max_images_per_request or 3)))
        vlm_model = (model or resolve_groq_model(self.root_dir, "vision_reader", DEFAULT_VISION_MODEL)).strip()
        batch_texts: List[Dict[str, Any]] = []
        p_toks = c_toks = t_toks = lat_ms = 0

        for start in range(0, len(page_images), batch_size):
            batch = page_images[start : start + batch_size]
            page_nums = [pg for pg, _ in batch]
            content_blocks: List[Dict[str, Any]] = [
                {
                    "type": "text",
                    "text": (
                        f"{user_prompt_prefix}\n" if user_prompt_prefix else ""
                    )
                    + f"Transcribe PDF page(s) {page_nums} verbatim in clean Markdown. "
                    + "Prefix each page strictly with `### [Page N]` on its own line.",
                }
            ]
            for pg, img_bytes in batch:
                b64 = base64.b64encode(img_bytes).decode("ascii")
                content_blocks.append({"type": "text", "text": f"[Image for Page {pg}]"})
                content_blocks.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})

            comp = self.complete(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": content_blocks},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=False,
                reasoning_effort=None,
                model_override=vlm_model,
            )
            p_toks += comp.prompt_tokens
            c_toks += comp.completion_tokens
            t_toks += comp.total_tokens
            lat_ms += comp.latency_ms
            batch_texts.append({"pages": page_nums, "text": comp.content, "model": comp.model})

        return {
            "model": vlm_model,
            "batches": batch_texts,
            "prompt_tokens": p_toks,
            "completion_tokens": c_toks,
            "total_tokens": t_toks,
            "latency_ms": lat_ms,
        }
