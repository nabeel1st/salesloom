"""Direct Groq Cloud Chat Completions client.

Every call goes through one shared rate limiter per model (at most N calls in flight, paced from the remaining
requests/tokens Groq reports with each answer, so calls wait instead of being rejected) and is written to a call
ledger. Limits, parallelism and model caps come from config.yaml (`profiles`, `llm.catalog`, `llm.limits`)."""

from __future__ import annotations

import base64
import contextlib
import contextvars
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from server.core.env import load_dotenv_file

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
RATE_LIMIT_RETRIES = 12  # 429 waits for a per-minute limit, beyond the ordinary retry budget
# Transient network failures worth a retry: unreachable host (URLError) or a reply cut off mid-stream
# (IncompleteRead, RemoteDisconnected, connection reset, read timeout). HTTPError is handled before these.
NETWORK_ERRORS = (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError)
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_VISION_MODEL = "qwen/qwen3.6-27b"
IMAGE_TOKENS_ESTIMATE = 1500  # a rendered tender page sent as an image, for pacing only (Groq reports the real count)


class DailyCapReached(RuntimeError):
    """Groq's daily request or token limit for a model is used up; the run stops cleanly and can be resumed later."""


# ---------------------------------------------------------------------------------------- settings (config.yaml)

_SETTINGS_CACHE: Dict[str, Any] = {}


def llm_settings(root_dir: Path) -> Dict[str, Any]:
    """Effective AI-call settings: the active profile (`system.environment`), the model catalog and `llm.limits`.
    Re-read when config.yaml changes."""
    path = Path(root_dir) / "config.yaml"
    mtime = path.stat().st_mtime if path.is_file() else 0.0
    cached = _SETTINGS_CACHE.get(str(path))
    if cached and cached[0] == mtime:
        return cached[1]
    cfg: Dict[str, Any] = {}
    if path.is_file():
        try:
            import yaml

            cfg = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace")) or {}
        except Exception:
            cfg = {}
    env = str((cfg.get("system") or {}).get("environment") or "local").strip().lower()
    profiles = cfg.get("profiles") or {}
    profile = dict(profiles.get(env) or profiles.get("local") or {})
    llm = cfg.get("llm") or {}
    limits = {"pace_from_headers": True, "safety_margin": 0.15, "on_daily_cap": "pause_and_notify",
              "ledger": "workspaces/_runtime_logs/llm_calls.jsonl", **(llm.get("limits") or {})}
    settings = {
        "environment": env,
        "profile": profile,
        "tier": str(profile.get("llm_tier") or "free"),
        "max_parallel_calls": max(1, int(profile.get("max_parallel_calls") or 2)),
        "max_render_parallel": max(1, int(profile.get("max_render_parallel") or 2)),
        "max_scan_workers": max(1, min(int(profile.get("max_scan_workers") or 1), os.cpu_count() or 1)),
        "catalog": {str(k).removeprefix("groq/"): v or {} for k, v in (llm.get("catalog") or {}).items()},
        "limits": limits,
    }
    _SETTINGS_CACHE[str(path)] = (mtime, settings)
    return settings


def model_entry(root_dir: Path, model: str) -> Dict[str, Any]:
    """The catalog entry of a model ({} when it is not listed)."""
    return llm_settings(root_dir)["catalog"].get(str(model).removeprefix("groq/"), {})


# ---------------------------------------------------------------------------------------- call context and ledger

_CALL_TAGS: contextvars.ContextVar[Dict[str, Any]] = contextvars.ContextVar("llm_call_tags", default={})
_LEDGER_LOCK = threading.Lock()


@contextlib.contextmanager
def llm_context(**tags: Any) -> Iterator[None]:
    """Tags every AI call made inside the block (e.g. rfp_id, step, page) in the call ledger."""
    token = _CALL_TAGS.set({**_CALL_TAGS.get(), **{k: v for k, v in tags.items() if v is not None}})
    try:
        yield
    finally:
        _CALL_TAGS.reset(token)


def run_parallel(fn: Callable[[Any], Any], items: Iterable[Any], *, workers: int,
                 on_done: Optional[Callable[[Any, Any], None]] = None) -> List[Any]:
    """`fn(item)` for every item on up to `workers` threads, each carrying the caller's `llm_context` tags (the shared
    rate limiter still paces every call). `items` may be a generator: each item starts as soon as it is produced, so a
    page scan can feed reading calls while it runs. Returns the results in item order; `on_done(item, result)` runs in
    the calling thread as each one finishes. The first error cancels the calls not yet started and is raised."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

    results: Dict[int, Any] = {}
    pending: Dict[Any, Tuple[int, Any]] = {}
    pool = ThreadPoolExecutor(max_workers=max(1, int(workers)), thread_name_prefix="llm-call")

    def settle(block: bool) -> None:
        if not pending:
            return
        done, _ = wait(list(pending), timeout=None if block else 0, return_when=FIRST_COMPLETED)
        for fut in done:
            i, item = pending.pop(fut)
            results[i] = fut.result()
            if on_done is not None:
                on_done(item, results[i])

    try:
        for i, item in enumerate(items):
            pending[pool.submit(contextvars.copy_context().run, fn, item)] = (i, item)
            settle(block=False)
        while pending:
            settle(block=True)
    except BaseException:
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown(wait=True)
    return [results[i] for i in sorted(results)]


def _write_ledger(root_dir: Path, entry: Dict[str, Any]) -> None:
    rel = str(llm_settings(root_dir)["limits"].get("ledger") or "").strip()
    if not rel or os.environ.get("PYTEST_CURRENT_TEST"):
        return
    path = Path(root_dir) / rel
    line = json.dumps({"ts": datetime.now(timezone.utc).isoformat(), **_CALL_TAGS.get(), **entry}, ensure_ascii=False)
    try:
        with _LEDGER_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except OSError:
        pass  # the ledger never stops an AI call


# ---------------------------------------------------------------------------------------- shared rate limiter

def _duration_seconds(value: Optional[str]) -> Optional[float]:
    """Groq durations: "7.66s", "120ms", "2m59.56s", "1h2m3s"."""
    if not value:
        return None
    total, matched = 0.0, False
    for amount, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|h|m|s)", value.strip().lower()):
        matched = True
        total += float(amount) * {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}[unit]
    if not matched:
        try:
            return float(value)
        except ValueError:
            return None
    return total


class RateLimiter:
    """One per model, shared by every thread of this process. At most `max_parallel` calls in flight; a call is held
    back while the last answer from Groq says the per-minute tokens (minus a safety margin) or the requests cannot
    take it, while the output tokens of the last minute plus those reserved would pass the output-per-minute limit
    (`otpm`: Groq enforces it but does not send it in headers, so it comes from the catalog), or while a "too many
    requests" pause is running."""

    def __init__(self, max_parallel: int, margin: float, tpm_hint: int = 0, otpm: int = 0) -> None:
        self.slots = threading.BoundedSemaphore(max(1, max_parallel))
        self.lock = threading.Lock()
        self.margin = max(0.0, min(0.5, margin))
        self.limit_tokens: Optional[int] = tpm_hint or None
        self.remaining_tokens: Optional[int] = None
        self.tokens_reset_at = 0.0
        self.remaining_requests: Optional[int] = None
        self.requests_reset_at = 0.0
        self.paused_until = 0.0
        self.reserved = 0
        self.otpm = max(0, int(otpm))
        self.output_window: List[Tuple[float, int]] = []  # (time, output tokens) of calls finished in the last minute
        self.reserved_output = 0

    def _output_wait(self, expected_output: int, now: float) -> float:
        if not self.otpm:
            return 0.0
        self.output_window = [(t, n) for t, n in self.output_window if now - t < 60.0]
        used = sum(n for _, n in self.output_window) + self.reserved_output
        budget = int(self.otpm * (1 - self.margin))
        if used == 0 or used + expected_output <= budget:  # one large call still runs on an idle minute
            return 0.0
        return max(0.5, 60.0 - (now - self.output_window[0][0])) if self.output_window else 1.0

    def _wait_needed(self, estimate: int, now: float, expected_output: int = 0) -> float:
        if self.paused_until > now:
            return self.paused_until - now
        output_wait = self._output_wait(expected_output, now)
        if output_wait > 0:
            return output_wait
        if self.remaining_requests is not None and self.remaining_requests <= 0 and self.requests_reset_at > now:
            return self.requests_reset_at - now
        if self.remaining_tokens is not None and self.tokens_reset_at > now:
            floor = int((self.limit_tokens or 0) * self.margin)
            need = min(estimate, int((self.limit_tokens or estimate) * (1 - self.margin)))  # one huge call still runs
            if self.remaining_tokens - self.reserved - need < floor:
                return self.tokens_reset_at - now
        return 0.0

    def acquire(self, estimate: int, expected_output: int = 0) -> float:
        """Blocks until the call may go; returns the seconds waited."""
        started = time.monotonic()
        self.slots.acquire()
        while True:
            with self.lock:
                wait = self._wait_needed(estimate, time.monotonic(), expected_output)
                if wait <= 0:
                    self.reserved += estimate
                    self.reserved_output += expected_output
                    return time.monotonic() - started
            time.sleep(min(wait, 5.0) + 0.05)

    def release(self, estimate: int, headers: Optional[Dict[str, str]] = None, *, expected_output: int = 0,
                output_tokens: int = 0) -> None:
        try:
            with self.lock:
                self.reserved = max(0, self.reserved - estimate)
                self.reserved_output = max(0, self.reserved_output - expected_output)
                if output_tokens:
                    self.output_window.append((time.monotonic(), int(output_tokens)))
                if headers:
                    self._learn(headers)
        finally:
            self.slots.release()

    def _learn(self, headers: Dict[str, str]) -> None:
        h = {str(k).lower(): str(v) for k, v in headers.items()}
        now = time.monotonic()

        def as_int(key: str) -> Optional[int]:
            try:
                return int(float(h[key]))
            except (KeyError, ValueError):
                return None

        if as_int("x-ratelimit-limit-tokens"):
            self.limit_tokens = as_int("x-ratelimit-limit-tokens")
        if as_int("x-ratelimit-remaining-tokens") is not None:
            self.remaining_tokens = as_int("x-ratelimit-remaining-tokens")
            self.tokens_reset_at = now + (_duration_seconds(h.get("x-ratelimit-reset-tokens")) or 60.0)
        if as_int("x-ratelimit-remaining-requests") is not None:
            self.remaining_requests = as_int("x-ratelimit-remaining-requests")
            self.requests_reset_at = now + (_duration_seconds(h.get("x-ratelimit-reset-requests")) or 60.0)

    def pause(self, seconds: float, headers: Optional[Dict[str, str]] = None) -> None:
        with self.lock:
            self.paused_until = max(self.paused_until, time.monotonic() + max(0.5, seconds))
            if headers:
                self._learn(headers)


_LIMITERS: Dict[str, RateLimiter] = {}
_LIMITERS_LOCK = threading.Lock()


def rate_limiter(root_dir: Path, model: str) -> RateLimiter:
    """The shared limiter of a model, sized from the active profile and the model's catalog entry."""
    key = str(model).removeprefix("groq/")
    with _LIMITERS_LOCK:
        if key not in _LIMITERS:
            settings = llm_settings(root_dir)
            entry = settings["catalog"].get(key, {})
            tier_limits = (entry.get("limits") or {}).get(settings["tier"]) or {}
            _LIMITERS[key] = RateLimiter(
                max_parallel=int(entry.get("max_parallel_calls") or 0) or settings["max_parallel_calls"],
                margin=float(settings["limits"].get("safety_margin", 0.15)),
                tpm_hint=int(tier_limits.get("tpm") or 0),
                otpm=int(tier_limits.get("otpm") or 0),
            )
        return _LIMITERS[key]


def _estimate_call_tokens(messages: List[Dict[str, Any]], max_tokens: int) -> int:
    chars, images = 0, 0
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str):
            chars += len(content)
        elif isinstance(content, list):
            for block in content:
                if block.get("type") == "image_url":
                    images += 1
                else:
                    chars += len(str(block.get("text") or ""))
    return chars // 4 + images * IMAGE_TOKENS_ESTIMATE + min(max_tokens, 1500)


def _is_daily_cap(body: str) -> bool:
    low = (body or "").lower()
    return "per day" in low or "(tpd)" in low or "(rpd)" in low


# ---------------------------------------------------------------------------------------- helpers for every AI caller

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)


def strip_think(text: str) -> str:
    """A model reply without its <think> reasoning block."""
    return _THINK_RE.sub("", text or "").strip()


def image_part(image: bytes, mime: str = "image/png") -> Dict[str, Any]:
    """A page image as a chat content part."""
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"}}


def parse_json_object(text: str) -> Optional[Dict[str, Any]]:
    """The JSON object in a model reply (bare, fenced or wrapped in prose), or None."""
    raw = salvage_json(strip_think(text))
    if raw is None:
        return None
    data = json.loads(raw)
    return data if isinstance(data, dict) else None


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
    finish_reason: str = ""  # "length" = cut off at max_tokens: the content is incomplete

    @property
    def cut_off(self) -> bool:
        return self.finish_reason == "length"


class GroqClient:
    """Groq Cloud REST client: any model of the config.yaml catalog, paced by the shared rate limiter, with retries."""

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
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            data["_headers"] = dict(resp.headers.items())  # rate-limit headers for the limiter
            return data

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
        cap = int(model_entry(self.root_dir, active_model).get("max_output_tokens") or 0)
        if cap and max_tokens > cap:
            max_tokens = cap  # Groq rejects a request above the model's cap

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
        if json_mode and reasoning_effort is None:  # the model's catalog says how JSON calls reason (none = no hidden tokens)
            reasoning_effort = str(model_entry(self.root_dir, active_model).get("json_reasoning") or "") or None
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        if (json_mode or reasoning_effort) and reasoning_effort != "none":
            payload["reasoning_format"] = "parsed"

        body_bytes = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "rfp-bid-engine/2.0",
        }

        retries = 0
        waited = 0.0
        start_time = time.monotonic()
        transport = self._transport_fn or self._default_transport
        limiter = rate_limiter(self.root_dir, active_model)
        estimate = _estimate_call_tokens(messages, max_tokens)
        expected_output = max(500, max_tokens // 2)  # reserved against the output-per-minute limit while in flight
        rate_limited = 0
        output_tokens = 0

        def ledger(outcome: str, usage: Optional[Dict[str, Any]] = None, error: str = "") -> None:
            usage = usage or {}
            _write_ledger(self.root_dir, {
                "model": active_model, "outcome": outcome, "retries": retries,
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "completion_tokens": int(usage.get("completion_tokens") or 0),
                "total_tokens": int(usage.get("total_tokens") or 0),
                "latency_ms": int((time.monotonic() - start_time) * 1000), "waited_ms": int(waited * 1000),
                **({"error": error[:300]} if error else {}),
            })

        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(GROQ_API_URL, data=body_bytes, headers=headers, method="POST")
            waited += limiter.acquire(estimate, expected_output)
            response_headers: Optional[Dict[str, str]] = None
            try:
                data = transport(req, self.timeout_seconds)
                response_headers = data.pop("_headers", None) if isinstance(data, dict) else None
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
                output_tokens = int(usage.get("completion_tokens") or 0)
                ledger("ok", usage)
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
                    finish_reason=str(choices[0].get("finish_reason") or ""),
                )
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace") if hasattr(exc, "read") else str(exc)
                exc_headers = dict(exc.headers.items()) if exc.headers else {}
                failed = _failed_generation(err_body) if exc.code == 400 and json_mode else None
                if failed is not None:
                    recovered = salvage_json(failed)
                    if recovered:  # the validator was stricter than needed: the output parses
                        ledger("ok_salvaged")
                        return GroqCompletion(content=recovered, model=active_model, retries=retries,
                                              latency_ms=int((time.monotonic() - start_time) * 1000))
                    if attempt < self.max_retries and "response_format" in payload:
                        # Retry once without Groq's strict JSON mode; the prompt still asks for JSON and the reply is
                        # reduced to its JSON object above. Callers parse and validate it as before.
                        retries += 1
                        payload.pop("response_format", None)
                        body_bytes = json.dumps(payload).encode("utf-8")
                        continue
                if exc.code == 429 and _is_daily_cap(err_body):
                    ledger("daily_cap", error=err_body)
                    reset = _duration_seconds(exc_headers.get("retry-after") or exc_headers.get("Retry-After"))
                    raise DailyCapReached(
                        f"Groq's daily limit for {active_model} is used up"
                        + (f" (resets in about {int(reset // 60)} min)" if reset else "")
                        + ". Pages already read are saved; run it again after the limit resets."
                    ) from exc
                if exc.code == 429 and rate_limited < RATE_LIMIT_RETRIES:
                    # a per-minute limit (tokens, output tokens, requests): wait as Groq says and try again, on top of
                    # the ordinary retry budget, so a busy minute never fails a whole qualification
                    rate_limited += 1
                    retries += 1
                    hint = re.search(r"try again in ([\d.]+m?s|[\dhms.]+)", err_body)
                    wait_s = (_duration_seconds(exc_headers.get("Retry-After") or exc_headers.get("retry-after"))
                              or (_duration_seconds(hint.group(1)) if hint else None) or 5.0)
                    limiter.pause(wait_s + 0.5, exc_headers)
                    continue
                if exc.code in (429, 502, 503, 504) and attempt < self.max_retries:
                    retries += 1
                    retry_after = _duration_seconds(
                        exc_headers.get("Retry-After") or exc_headers.get("retry-after")
                    ) or _duration_seconds(exc_headers.get("x-ratelimit-reset-tokens"))
                    wait_s = retry_after if retry_after is not None else min(30.0, 2.0**attempt * 2.0)
                    limiter.pause(wait_s, exc_headers)  # every thread on this model waits, not only this one
                    continue
                ledger(f"http_{exc.code}", error=err_body)
                raise RuntimeError(f"Groq API HTTP {exc.code}: {err_body}") from exc
            except NETWORK_ERRORS as exc:  # unreachable, or the connection dropped mid-reply: try again
                reason = str(getattr(exc, "reason", "") or exc) or type(exc).__name__
                if attempt < self.max_retries:
                    retries += 1
                    time.sleep(min(15.0, 1.5 * (attempt + 1)))
                    continue
                ledger("network_error", error=reason)
                raise RuntimeError(f"Groq API network error: {reason}") from exc
            finally:
                limiter.release(estimate, response_headers, expected_output=expected_output, output_tokens=output_tokens)
                output_tokens = 0

        ledger("retries_exhausted")
        raise RuntimeError("Groq API call exhausted retry budget.")

    def ask(
        self,
        system: str,
        text: str,
        *,
        images: Sequence[bytes] = (),
        image_mime: str = "image/png",
        max_tokens: int = 4096,
        json_mode: bool = False,
        model: Optional[str] = None,
        temperature: float = 0.0,
    ) -> GroqCompletion:
        """One system + user turn; the user turn carries the text and any page images. Paced and ledgered like
        every other call."""
        content: Any = text if not images else [{"type": "text", "text": text}, *(image_part(i, image_mime) for i in images)]
        return self.complete(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=json_mode,
            reasoning_effort=None,
            model_override=model,
        )