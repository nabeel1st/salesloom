"""Proposal files in a bid workspace (`workspaces/<rfp_id>/proposal/`), the engine's config, and the AI caller."""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from server.shared.io import atomic_write_json, load_yaml_safe, read_json_safe

ENGINE_DIR = Path(__file__).resolve().parent
REPO_ROOT = ENGINE_DIR.parent.parent


def config() -> Dict[str, Any]:
    return load_yaml_safe(ENGINE_DIR / "config.yaml")


def branding() -> Dict[str, Any]:
    """Company look for exported proposals and diagrams (`branding.yaml`, edited from Settings > Templates)."""
    return load_yaml_safe(ENGINE_DIR / "branding.yaml").get("branding", {})


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def prompt(name: str) -> str:
    return (ENGINE_DIR / "prompts" / f"{name}.md").read_text(encoding="utf-8")


def normalize(text: str) -> str:
    """Lowercase letters and digits only: the form used to compare quotes and sentences with their source."""
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def words(text: str) -> set:
    return set(re.findall(r"[a-z0-9]{3,}", (text or "").lower()))


def overlap(a: str, b: str) -> float:
    wa, wb = words(a), words(b)
    return len(wa & wb) / max(1, min(len(wa), len(wb)))


class ProposalNotReady(ValueError):
    """A step was asked to run before the files it reads exist."""


class Store:
    """Reads and writes one bid's proposal files. Every write is atomic."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace = workspace_dir
        self.dir = workspace_dir / "proposal"
        self.sections_dir = self.dir / "sections"
        self.artifacts = workspace_dir / "artifacts"
        self.output = workspace_dir / "output"

    def path(self, name: str) -> Path:
        return self.dir / name

    def read(self, name: str, default: Any = None) -> Any:
        return read_json_safe(self.path(name), default)

    def need(self, name: str, step: str) -> Any:
        data = self.read(name)
        if data is None:
            raise ProposalNotReady(f"{step} needs proposal/{name}; run the earlier step first.")
        return data

    def write(self, name: str, data: Any) -> None:
        self.path(name).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.path(name), data)

    def write_artifact(self, name: str, text: str) -> None:
        """Human-readable copies in artifacts/ (shown in the Deliverables view)."""
        self.artifacts.mkdir(parents=True, exist_ok=True)
        tmp = self.artifacts / f".{name}.tmp"
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.artifacts / name)

    # ---------------------------------------------------------------- sections

    def section(self, section_id: str) -> Optional[Dict[str, Any]]:
        return read_json_safe(self.sections_dir / f"{section_id}.json")

    def sections(self, plan: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Sections in plan order; a planned section that has no file yet is skipped."""
        found = [self.section(s["id"]) for s in plan["sections"]]
        return [s for s in found if s]

    def save_section(self, section: Dict[str, Any], *, author: str, reason: str) -> Dict[str, Any]:
        self.sections_dir.mkdir(parents=True, exist_ok=True)
        old = self.section(section["id"])
        section["version"] = (old or {}).get("version", 0) + 1
        section["updated_at"] = now_iso()
        atomic_write_json(self.sections_dir / f"{section['id']}.json", section)
        with open(self.sections_dir / f"{section['id']}.history.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"version": section["version"], "author": author, "reason": reason,
                                 "at": section["updated_at"], "markdown": section.get("markdown", "")}) + "\n")
        return section

    def history(self, section_id: str) -> List[Dict[str, Any]]:
        file = self.sections_dir / f"{section_id}.history.jsonl"
        if not file.is_file():
            return []
        return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines() if line.strip()]


# --------------------------------------------------------------------------- AI

Call = Callable[[str, str, str, int, float], Tuple[str, Dict[str, int]]]


def _groq_call(model: str, system: str, user: str, max_tokens: int, temperature: float) -> Tuple[str, Dict[str, int]]:
    from server.llm.groq_client import GroqClient

    client = GroqClient(REPO_ROOT, model=model, timeout_seconds=300)
    if not client.is_configured():
        raise RuntimeError("GROQ_API_KEY is not configured")
    done = client.complete([{"role": "system", "content": system}, {"role": "user", "content": user}],
                           temperature=temperature, max_tokens=max_tokens, json_mode=True)
    return done.content, {"prompt_tokens": done.prompt_tokens, "completion_tokens": done.completion_tokens,
                          "total_tokens": done.total_tokens, "model": done.model}


class Ai:
    """JSON-only AI calls, one model per step (config `models`), with token totals. `call` is injectable for tests."""

    def __init__(self, call: Optional[Call] = None, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.cfg = cfg or config()
        self._call = call or _groq_call
        self.usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "models": []}
        self._lock = threading.Lock()

    def model(self, step: str) -> str:
        from server.llm.groq_client import resolve_groq_model

        return self.cfg["models"].get(step) or resolve_groq_model(REPO_ROOT, "deep_drafting")

    def json(self, step: str, system: str, user: str) -> Dict[str, Any]:
        settings = self.cfg["llm"]
        model = self.model(step)
        last_error = ""
        for attempt in range(1 + int(settings["json_retries"])):
            note = f"\n\nYour previous answer was not valid JSON ({last_error}). Return one JSON object only." if attempt else ""
            text, usage = self._call(model, system, user + note, int(settings["max_output_tokens"][step]),
                                     float(settings["temperature"]))
            with self._lock:
                self.usage["calls"] += 1
                for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    self.usage[key] += int(usage.get(key, 0))
                if usage.get("model", model) not in self.usage["models"]:
                    self.usage["models"].append(usage.get("model", model))
            try:
                data = json.loads(_json_text(text))
                if isinstance(data, dict):
                    return data
                last_error = "not an object"
            except json.JSONDecodeError as exc:
                last_error = str(exc)[:80]
        raise RuntimeError(f"AI step '{step}' returned invalid JSON: {last_error}")

    def map(self, fn: Callable[[Any], Any], items: Iterable[Any]) -> List[Any]:
        items = list(items)
        workers = max(1, min(int(self.cfg["llm"]["concurrency"]), len(items) or 1))
        if workers == 1:
            return [fn(item) for item in items]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(fn, items))


def _json_text(text: str) -> str:
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fenced:
        return fenced.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if start != -1 and end > start else text
