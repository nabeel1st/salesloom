"""Lightweight zero-dependency .env loader for rfp-bid-engine."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict

_DOTENV_LOADED_VALUES: Dict[str, str] = {}


def load_dotenv_file(root_dir: Path) -> None:
    """Loads key=value pairs from root .env into os.environ, hot-reloading values originally sourced from .env."""
    env_path = root_dir / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key:
            continue
        current = os.environ.get(key)
        prev_loaded = _DOTENV_LOADED_VALUES.get(key)
        if current is None or not current.strip() or (prev_loaded is not None and current == prev_loaded):
            os.environ[key] = value
            _DOTENV_LOADED_VALUES[key] = value
