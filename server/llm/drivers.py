"""Execution drivers for Groq Direct and optional OpenClaw gateway/CLI fallback."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

_ACTIVE_OPENCLAW_PROCS: Dict[str, subprocess.Popen[str]] = {}
_WIN_CLI_SAFE_PROMPT_CHARS = 4000


def _first_non_empty_str(*values: Any) -> str:
    for val in values:
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def extract_openclaw_cli_result(raw_stdout: str) -> Tuple[str, Dict[str, Any]]:
    """Extracts assistant text and token/model telemetry from `openclaw agent --json` output."""
    cleaned = (raw_stdout or "").strip()
    if not cleaned:
        return "", {}
    try:
        envelope = json.loads(cleaned)
    except ValueError:
        # Handle occasional log prefix lines before final JSON object
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            return cleaned, {}
        try:
            envelope = json.loads(cleaned[start : end + 1])
        except ValueError:
            return cleaned, {}

    if not isinstance(envelope, dict):
        return cleaned, {}

    result_obj = envelope.get("result") if isinstance(envelope.get("result"), dict) else envelope
    payloads = result_obj.get("payloads") if isinstance(result_obj.get("payloads"), list) else []
    payload_texts = [
        str(p.get("text") or "").strip()
        for p in payloads
        if isinstance(p, dict) and str(p.get("text") or "").strip()
    ]
    text = "\n\n".join(payload_texts) if payload_texts else _first_non_empty_str(
        result_obj.get("text"),
        result_obj.get("reply"),
        result_obj.get("content"),
        envelope.get("text"),
        envelope.get("reply"),
    )

    meta = result_obj.get("meta") if isinstance(result_obj.get("meta"), dict) else {}
    agent_meta = meta.get("agentMeta") if isinstance(meta.get("agentMeta"), dict) else {}
    usage = agent_meta.get("usage") if isinstance(agent_meta.get("usage"), dict) else (
        result_obj.get("usage") if isinstance(result_obj.get("usage"), dict) else {}
    )
    telemetry: Dict[str, Any] = {
        "prompt_tokens": int(usage.get("input") or usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("output") or usage.get("completion_tokens") or 0),
        "total_tokens": int(usage.get("total") or usage.get("total_tokens") or 0),
        "duration_ms": int(meta.get("durationMs") or result_obj.get("durationMs") or 0),
        "model": str(agent_meta.get("model") or result_obj.get("model") or "openclaw").strip() or "openclaw",
    }
    return (text or cleaned), telemetry


def check_openclaw_health(gateway_url: str) -> bool:
    parsed = urlparse(gateway_url)
    if not parsed.scheme or not parsed.netloc:
        return False
    health_url = f"{parsed.scheme}://{parsed.netloc}/health"
    try:
        with urllib.request.urlopen(health_url, timeout=1.5) as resp:
            return resp.status < 500
    except Exception:
        return False


def is_openclaw_cli_available() -> bool:
    return bool(shutil.which("openclaw") or shutil.which("openclaw.cmd"))


def call_openclaw_http(prompt: str, model: str, timeout: int = 180) -> Optional[str]:
    gateway_url = os.environ.get("OPENCLAW_GATEWAY_URL", "").strip()
    api_key = os.environ.get("OPENCLAW_API_KEY", "").strip()
    if not gateway_url or not api_key or api_key == "your_openclaw_gateway_api_key":
        return None

    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        gateway_url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
            choices = body.get("choices") or []
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message") or {}
                content = str(msg.get("content") or "").strip()
                if content:
                    return content
    except (urllib.error.URLError, TimeoutError, ValueError):
        return None
    return None


def invoke_openclaw_agent_cli(
    root_dir: Path,
    agent_id: str,
    prompt: str,
    timeout: int = 300,
    conv_id: Optional[str] = None,
    local: bool = False,
    json_output: bool = False,
    session_id: Optional[str] = None,
) -> str:
    """Runs `openclaw agent --agent <agent_id>` safely via stdin for long prompts and returns stdout."""
    openclaw_bin = shutil.which("openclaw") or shutil.which("openclaw.cmd") or "openclaw"
    child_env = os.environ.copy()
    # Avoid OpenClaw rejecting HTTP chat-completions URL env override when using local Gateway auth
    if not child_env.get("OPENCLAW_GATEWAY_TOKEN", "").strip() and not child_env.get("OPENCLAW_GATEWAY_PASSWORD", "").strip():
        child_env.pop("OPENCLAW_GATEWAY_URL", None)

    use_local = local or (child_env.get("OPENCLAW_LOCAL", "").strip().lower() in {"1", "true", "yes"})
    use_stdin = len(prompt) > _WIN_CLI_SAFE_PROMPT_CHARS or "\n" in prompt

    cmd = [openclaw_bin, "agent"]
    if use_local:
        cmd.append("--local")
    if json_output:
        cmd.append("--json")
    if session_id and session_id.strip():
        cmd.extend(["--session-id", session_id.strip()])
    cmd.extend(["--agent", agent_id, "--timeout", str(max(10, int(timeout)))])
    if use_stdin:
        cmd.extend(["--message-file", "-"])
    else:
        cmd.extend(["--message", prompt])

    stdin_payload = prompt if use_stdin else None
    if conv_id is not None:
        proc = subprocess.Popen(
            cmd,
            cwd=str(root_dir),
            env=child_env,
            stdin=subprocess.PIPE if use_stdin else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        _ACTIVE_OPENCLAW_PROCS[conv_id] = proc
        try:
            stdout, stderr = proc.communicate(input=stdin_payload, timeout=timeout)
            if proc.returncode != 0:
                detail = (stderr or stdout or "").strip()
                raise RuntimeError(detail or f"OpenClaw exited with code {proc.returncode}")
            return (stdout or "").strip()
        finally:
            _ACTIVE_OPENCLAW_PROCS.pop(conv_id, None)

    proc_res = subprocess.run(
        cmd,
        cwd=str(root_dir),
        env=child_env,
        input=stdin_payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc_res.returncode != 0:
        detail = (proc_res.stderr or proc_res.stdout or "").strip()
        raise RuntimeError(f"OpenClaw agent '{agent_id}' failed (exit {proc_res.returncode}): {detail}")
    return (proc_res.stdout or "").strip()


def invoke_openclaw_agent_json(
    root_dir: Path,
    agent_id: str,
    prompt: str,
    *,
    timeout: int = 300,
    local: bool = False,
    session_id: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Executes `openclaw agent --json` and returns `(extracted_text, telemetry)`."""
    raw = invoke_openclaw_agent_cli(
        root_dir=root_dir,
        agent_id=agent_id,
        prompt=prompt,
        timeout=timeout,
        local=local,
        json_output=True,
        session_id=session_id,
    )
    return extract_openclaw_cli_result(raw)


def call_openclaw_chat(
    root_dir: Path,
    conversation_id: str,
    agent_id: str,
    model: str,
    prompt: str,
) -> Tuple[str, str]:
    reply = call_openclaw_http(prompt, model=model)
    if reply:
        return reply, "openclaw-http"
    return invoke_openclaw_agent_cli(root_dir, agent_id=agent_id, prompt=prompt, conv_id=conversation_id), "openclaw-cli"


def abort_openclaw_process(conversation_id: str) -> None:
    proc = _ACTIVE_OPENCLAW_PROCS.pop(conversation_id, None)
    if proc and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
