"""Shared atomic file I/O, JSON, YAML, and secret masking helpers."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

import yaml


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Writes text atomically via sibling temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.tmp")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)


def atomic_write_json(path: Path, data: Any, indent: int = 2) -> None:
    """Serializes JSON atomically to disk."""
    atomic_write_text(path, json.dumps(data, indent=indent), encoding="utf-8")


def read_json_safe(path: Path, default: Any = None) -> Any:
    """Reads JSON from path returning `default` if missing or corrupt."""
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def load_yaml_safe(path: Path) -> Dict[str, Any]:
    """Loads a YAML mapping from disk, returning {} if absent or empty."""
    if not path.is_file():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}


def mask_secret(val: str) -> str:
    """Masks sensitive API tokens while preserving short prefix/suffix hints."""
    clean = (val or "").strip()
    if len(clean) <= 8:
        return "••••" if clean else ""
    return f"{clean[:4]}••••{clean[-4:]}"
