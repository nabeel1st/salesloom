"""Shared atomic file I/O, JSON, YAML, and secret masking helpers."""

from __future__ import annotations

import copy
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Union

import yaml


def replace_with_retry(src: Union[str, Path], dst: Union[str, Path], attempts: int = 12) -> None:
    """os.replace that survives Windows sharing locks. On Windows the rename fails with PermissionError
    (WinError 5 / 32) while another process (the UI polling state, an antivirus or indexer scan, a second server)
    has the target open for a moment; waiting briefly and retrying succeeds."""
    delay = 0.05
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 1.0)


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Writes text atomically via sibling temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.tmp")
    tmp.write_text(text, encoding=encoding)
    replace_with_retry(tmp, path)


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


_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # libyaml when installed: same result, much faster
_YAML_CACHE: Dict[str, tuple] = {}


def file_stamp(path: Path) -> tuple:
    """(modified time in ns, size): changes whenever the file is rewritten; the key for the read caches here."""
    stat = Path(path).stat()
    return stat.st_mtime_ns, stat.st_size


def load_yaml_safe(path: Path) -> Dict[str, Any]:
    """Loads a YAML mapping from disk, returning {} if absent or empty. Parsed once per version of the file (config
    files are read on every request); each caller gets its own copy, so changing it never changes the cache."""
    path = Path(path)
    if not path.is_file():
        return {}
    key, stamp = str(path.resolve()), file_stamp(path)
    cached = _YAML_CACHE.get(key)
    if cached is None or cached[0] != stamp:
        data = yaml.load(path.read_text(encoding="utf-8-sig"), Loader=_YAML_LOADER) or {}
        cached = _YAML_CACHE[key] = (stamp, data)
    return copy.deepcopy(cached[1])


def mask_secret(val: str) -> str:
    """Masks sensitive API tokens while preserving short prefix/suffix hints."""
    clean = (val or "").strip()
    if len(clean) <= 8:
        return "••••" if clean else ""
    return f"{clean[:4]}••••{clean[-4:]}"
