"""Safe Recursive Archive Unpacker & Multi-Attachment Collector (`engines/qualifier/core/archive_unpacker.py`).

Unpacks tender bundles (`.zip`, `.tar`, `.tgz`, `.tar.gz`, `.tar.bz2`, `.tar.xz`, `.gz`,
plus `.7z`/`.rar` when supported extractors are available) with Zip-Slip path-traversal
protection, member/size caps, and SHA-256 deduplication so every inner PDF, Office file,
CSV, text file, or scanned notice image reaches `DocReader` cleanly.
"""

from __future__ import annotations

import gzip
import hashlib
import re
import shutil
import subprocess
import tarfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Set, Tuple

READABLE_DOC_EXTS: Set[str] = {
    ".pdf",
    ".docx",
    ".doc",
    ".xlsx",
    ".xls",
    ".csv",
    ".md",
    ".txt",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".tif",
    ".tiff",
    ".bmp",
}

IMAGE_DOC_EXTS: Set[str] = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}

ARCHIVE_EXTS: Set[str] = {".zip", ".tar", ".tgz", ".gz", ".bz2", ".xz", ".7z", ".rar"}

_MAX_MEMBERS = 250
_MAX_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
_SKIP_PARTS = {"__macosx", ".ds_store", "thumbs.db"}


@dataclass
class UnpackResult:
    files: List[Path] = field(default_factory=list)
    display_names: dict[Path, str] = field(default_factory=dict)
    unpacked_archives: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def is_archive_path(path: Path) -> bool:
    name_low = path.name.lower()
    if any(name_low.endswith(ext) for ext in (".tar.gz", ".tar.bz2", ".tar.xz")):
        return True
    return path.suffix.lower() in ARCHIVE_EXTS


def is_readable_doc_path(path: Path) -> bool:
    return path.suffix.lower() in READABLE_DOC_EXTS


def _is_junk_entry(rel_parts: Tuple[str, ...], filename: str) -> bool:
    low_name = filename.lower()
    if low_name.startswith("~$") or low_name in _SKIP_PARTS:
        return True
    return any(p.lower() in _SKIP_PARTS for p in rel_parts)


def _safe_rel_target(dest_root: Path, member_name: str) -> Path:
    parts = [re.sub(r'[<>:"|?*\x00-\x1f]+', "_", p) for p in Path(member_name.replace("\\", "/")).parts if p not in ("", ".", "..", "/", "\\")]
    if not parts:
        raise ValueError(f"Invalid empty archive entry '{member_name}'.")
    target = (dest_root / Path(*parts)).resolve()
    root_res = dest_root.resolve()
    if not target.is_relative_to(root_res):
        raise ValueError(f"Blocked unsafe archive path traversal entry '{member_name}'.")
    return target


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_single_archive(archive_path: Path, target_dir: Path) -> Tuple[List[Path], List[str]]:
    """Extracts one archive safely into `target_dir` and returns `(extracted_paths, warnings)`."""
    name_low = archive_path.name.lower()
    suf = archive_path.suffix.lower()
    target_dir.mkdir(parents=True, exist_ok=True)
    extracted: List[Path] = []
    warnings: List[str] = []

    if suf == ".zip":
        if not zipfile.is_zipfile(archive_path):
            return [], [f"[{archive_path.name}] File has .zip extension but is not a valid ZIP archive."]
        total_bytes = 0
        with zipfile.ZipFile(archive_path, "r") as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > _MAX_MEMBERS:
                raise ValueError(f"ZIP '{archive_path.name}' exceeds {_MAX_MEMBERS}-file extraction safety cap.")
            for info in infos:
                rel = Path(info.filename.replace("\\", "/"))
                if _is_junk_entry(rel.parts[:-1], rel.name):
                    continue
                total_bytes += max(0, info.file_size)
                if total_bytes > _MAX_UNCOMPRESSED_BYTES:
                    raise ValueError(f"ZIP '{archive_path.name}' exceeds {_MAX_UNCOMPRESSED_BYTES // (1024*1024)} MB cap.")
                dest = _safe_rel_target(target_dir, info.filename)
                dest.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with zf.open(info, "r") as src_fh, open(dest, "wb") as out_fh:
                        shutil.copyfileobj(src_fh, out_fh, length=65536)
                    if dest.stat().st_size > 0:
                        extracted.append(dest)
                except RuntimeError as exc:
                    warnings.append(f"[{archive_path.name} -> {info.filename}] Skipped encrypted/corrupt member ({exc}).")
        return extracted, warnings

    if any(name_low.endswith(x) for x in (".tar", ".tgz", ".tar.gz", ".tar.bz2", ".tar.xz")):
        total_bytes = 0
        with tarfile.open(archive_path, "r:*") as tf:
            members = [m for m in tf.getmembers() if m.isfile()]
            if len(members) > _MAX_MEMBERS:
                raise ValueError(f"TAR '{archive_path.name}' exceeds {_MAX_MEMBERS}-file extraction safety cap.")
            for member in members:
                rel = Path(member.name.replace("\\", "/"))
                if _is_junk_entry(rel.parts[:-1], rel.name):
                    continue
                total_bytes += max(0, member.size)
                if total_bytes > _MAX_UNCOMPRESSED_BYTES:
                    raise ValueError(f"TAR '{archive_path.name}' exceeds {_MAX_UNCOMPRESSED_BYTES // (1024*1024)} MB cap.")
                dest = _safe_rel_target(target_dir, member.name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                fh = tf.extractfile(member)
                if fh is not None:
                    with fh, open(dest, "wb") as out_fh:
                        shutil.copyfileobj(fh, out_fh, length=65536)
                    if dest.stat().st_size > 0:
                        extracted.append(dest)
        return extracted, warnings

    if suf == ".gz":
        inner_name = archive_path.stem or "extracted_file"
        dest = _safe_rel_target(target_dir, inner_name)
        written = 0
        with gzip.open(archive_path, "rb") as src_fh, open(dest, "wb") as out_fh:
            while True:
                chunk = src_fh.read(65536)
                if not chunk:
                    break
                written += len(chunk)
                if written > _MAX_UNCOMPRESSED_BYTES:
                    raise ValueError(f"GZIP '{archive_path.name}' exceeds size safety cap.")
                out_fh.write(chunk)
        if dest.stat().st_size > 0:
            extracted.append(dest)
        return extracted, warnings

    if suf == ".7z":
        try:
            import py7zr  # type: ignore

            with py7zr.SevenZipFile(archive_path, mode="r") as z:
                z.extractall(path=target_dir)
            for p in sorted(target_dir.rglob("*")):
                if p.is_file() and p.resolve().is_relative_to(target_dir.resolve()):
                    extracted.append(p)
            return extracted, warnings
        except ImportError:
            pass
        seven_bin = shutil.which("7z") or shutil.which("7za")
        if seven_bin:
            proc = subprocess.run([seven_bin, "x", "-y", f"-o{target_dir}", str(archive_path)], capture_output=True, text=True, timeout=45)
            if proc.returncode == 0:
                for p in sorted(target_dir.rglob("*")):
                    if p.is_file() and p.resolve().is_relative_to(target_dir.resolve()):
                        extracted.append(p)
                return extracted, warnings
        warnings.append(f"[{archive_path.name}] .7z archive could not be unpacked cleanly (install `py7zr` or `7z`).")
        return [], warnings

    if suf == ".rar":
        try:
            import rarfile  # type: ignore

            with rarfile.RarFile(archive_path) as rf:
                rf.extractall(path=target_dir)
            for p in sorted(target_dir.rglob("*")):
                if p.is_file() and p.resolve().is_relative_to(target_dir.resolve()):
                    extracted.append(p)
            return extracted, warnings
        except Exception:
            unrar_bin = shutil.which("unrar") or shutil.which("7z")
            if unrar_bin:
                cmd = [unrar_bin, "x", "-y", str(archive_path), str(target_dir)] if "unrar" in Path(unrar_bin).name.lower() else [unrar_bin, "x", "-y", f"-o{target_dir}", str(archive_path)]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
                if proc.returncode == 0:
                    for p in sorted(target_dir.rglob("*")):
                        if p.is_file() and p.resolve().is_relative_to(target_dir.resolve()):
                            extracted.append(p)
                    return extracted, warnings
        warnings.append(f"[{archive_path.name}] .rar archive could not be unpacked automatically (install `unrar`/`7z` or extract manually).")
        return [], warnings

    return [], warnings


def unpack_and_collect_documents(
    file_paths: List[Path],
    *,
    extract_root: Path,
    max_depth: int = 3,
) -> UnpackResult:
    """Recursively unpacks archives and collects all SHA-256 deduplicated readable documents."""
    res = UnpackResult()
    seen_hashes: Set[str] = set()
    extract_root.mkdir(parents=True, exist_ok=True)

    def _walk(paths: List[Path], depth: int, prefix: str) -> None:
        for idx, p in enumerate(sorted(paths, key=lambda x: x.name.lower()), start=1):
            if not p.exists() or not p.is_file() or p.stat().st_size <= 0:
                continue
            if _is_junk_entry((), p.name):
                continue
            if is_archive_path(p):
                if depth >= max_depth:
                    res.warnings.append(f"[{p.name}] Nested archive exceeded max depth ({max_depth}); skipped.")
                    continue
                target_dir = extract_root / f"d{depth}_{idx}_{re.sub(r'[^a-zA-Z0-9._-]+', '_', p.stem)[:36]}"
                if target_dir.exists():
                    shutil.rmtree(target_dir, ignore_errors=True)
                try:
                    inner_files, ext_warnings = _extract_single_archive(p, target_dir)
                    res.unpacked_archives.append(p.name)
                    res.warnings.extend(ext_warnings)
                    next_prefix = f"{prefix}{p.name} :: "
                    _walk(inner_files, depth + 1, next_prefix)
                except Exception as exc:
                    res.warnings.append(f"[{p.name}] Failed to unpack archive: {exc}")
                continue

            if is_readable_doc_path(p):
                sha = _sha256_file(p)
                if sha in seen_hashes:
                    continue
                seen_hashes.add(sha)
                res.files.append(p)
                res.display_names[p] = f"{prefix}{p.name}"
            else:
                res.warnings.append(f"[{prefix}{p.name}] Unsupported file extension '{p.suffix.lower()}'; skipped.")

    _walk(list(file_paths), depth=0, prefix="")
    return res
