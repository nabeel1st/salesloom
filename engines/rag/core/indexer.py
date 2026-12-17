"""Unified Hybrid RAG Indexing, JSON-Tree Cards & Sync Manager (`engines/rag/`).

Consolidates three cohesive stages into one file:
  1. JSON Document-Tree & Card Extraction (`load_doc_registry_lookup`, `extract_document_cards`)
  2. Incremental SHA-256 Hybrid Indexer (`KnowledgeSyncService` writing `LanceDB` + `chunks.json` + unified `manifest.json`)
  3. Async Sync Job Runner, History & Bucket Inventory (`start_sync_job`, `list_all_kb_files`)
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple
import uuid
import yaml

from engines.rag.core.privacy import PrivacyGuard
from engines.rag.core.schemas import (
    RagCard,
    load_rag_settings,
    load_schema_adapters_config,
    resolve_rag_paths,
)
from server.core.state import compute_sha256
from server.shared.io import atomic_write_json, read_json_safe

if TYPE_CHECKING:
    from engines.qualifier.core.doc_reader import DocReader


# ==============================================================================
# 1. JSON Document-Tree & Card Extraction
# ==============================================================================

def _human_label(key: str) -> str:
    return re.sub(r"\s+", " ", key.replace("_", " ")).strip().title()


def _first_scalar(obj: Dict[str, Any], candidate_keys: List[str]) -> str:
    for k in candidate_keys:
        val = obj.get(k)
        if isinstance(val, (str, int, float)) and str(val).strip():
            return str(val).strip()
    return ""


def _bool_flag(obj: Dict[str, Any], candidate_keys: List[str]) -> bool:
    for k in candidate_keys:
        if k in obj and isinstance(obj[k], bool):
            return obj[k]
    return False


def _render_value_lines(val: Any, indent: int = 0) -> List[str]:
    prefix = "  " * indent
    if isinstance(val, dict):
        lines: List[str] = []
        for k, v in val.items():
            if isinstance(v, (dict, list)):
                if isinstance(v, list) and v and all(not isinstance(x, (dict, list)) for x in v):
                    lines.append(f"{prefix}- {_human_label(k)}: {', '.join(str(x) for x in v)}")
                else:
                    lines.append(f"{prefix}- {_human_label(k)}:")
                    lines.extend(_render_value_lines(v, indent + 1))
            elif v is not None and str(v).strip() != "":
                lines.append(f"{prefix}- {_human_label(k)}: {v}")
        return lines
    if isinstance(val, list):
        lines = []
        for item in val:
            if isinstance(item, dict):
                summary_parts = [
                    f"{_human_label(k)}={v}"
                    for k, v in item.items()
                    if not isinstance(v, (dict, list)) and v is not None and str(v).strip() != ""
                ]
                if summary_parts:
                    lines.append(f"{prefix}  * " + " | ".join(summary_parts))
                for k, v in item.items():
                    if isinstance(v, (dict, list)):
                        lines.append(f"{prefix}    - {_human_label(k)}:")
                        lines.extend(_render_value_lines(v, indent + 3))
            elif item is not None and str(item).strip() != "":
                lines.append(f"{prefix}  * {item}")
        return lines
    return [f"{prefix}{val}"] if val is not None else []


def load_doc_registry_lookup(directories: List[Path]) -> Dict[str, Dict[str, Any]]:
    """Loads optional `documents_metadata_registry*.json` from watched dirs for provenance lookup."""
    lookup: Dict[str, Dict[str, Any]] = {}
    for folder in directories:
        if not folder.is_dir():
            continue
        for reg_path in sorted(folder.rglob("documents_metadata_registry*.json")):
            try:
                data = json.loads(reg_path.read_text(encoding="utf-8"))
                for doc in data.get("documents") or []:
                    if isinstance(doc, dict) and doc.get("document_id"):
                        lookup[str(doc["document_id"])] = doc
            except Exception:
                continue
    return lookup


def extract_json_tree_cards(
    file_path: Path,
    *,
    root_dir: Path,
    source_label: str,
    privacy_guard: PrivacyGuard,
    doc_registry: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[RagCard]:
    """Converts any structured JSON file cleanly into unprechunked, PII-safe semantic cards."""
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raw = {"records": raw}

    adapters = load_schema_adapters_config(root_dir)
    skip_keys = set(adapters.get("skip_top_keys") or ["schema_version", "generated_at", "chunking_policy"])
    meta_keys = adapters.get("metadata_keys") or {}
    id_keys = list(meta_keys.get("id") or ["project_id", "document_id", "id", "registration_number", "domain", "category"])
    title_keys = list(meta_keys.get("title") or ["project_title", "title", "domain", "registration_type", "legal_name", "name", "file_name"])
    date_keys = list(meta_keys.get("date") or ["award_date", "issue_date", "audit_report_date", "effective_date", "doc_date"])
    sens_keys = list(meta_keys.get("sensitivity_tier") or ["sensitivity_tier", "classification"])
    old_keys = list(meta_keys.get("older_version") or ["is_older_version"])
    ocr_keys = list(meta_keys.get("ocr_required") or ["ocr_required"])
    ref_keys = list(meta_keys.get("doc_refs") or ["source_document_id", "source_document_ids", "document_id"])
    max_chars = int(adapters.get("section_max_chars", 2600))

    cards: List[RagCard] = []
    default_date = str(raw.get("generated_at") or "")[:10]
    reg = doc_registry or {}

    def _enrich_from_registry(obj: Dict[str, Any]) -> Tuple[Optional[str], str, bool, bool, str]:
        doc_id: Optional[str] = None
        for rk in ref_keys:
            rv = obj.get(rk)
            if isinstance(rv, str) and rv.strip():
                doc_id = rv.strip()
                break
            if isinstance(rv, list) and rv:
                doc_id = str(rv[0]).strip()
                break
        reg_entry = reg.get(doc_id or "", {})
        tier = _first_scalar(obj, sens_keys) or _first_scalar(reg_entry, sens_keys) or "public_proposal_safe"
        is_old = _bool_flag(obj, old_keys) or _bool_flag(reg_entry, old_keys)
        ocr_req = _bool_flag(obj, ocr_keys) or _bool_flag(reg_entry, ocr_keys)
        dt = (_first_scalar(obj, date_keys) or _first_scalar(reg_entry, date_keys) or default_date)[:10]
        return doc_id, privacy_guard.normalize_tier(tier), is_old, ocr_req, dt

    def _emit_card(
        section_path: str,
        page_or_row: str,
        body_lines: List[str],
        *,
        doc_id: Optional[str],
        tier: str,
        is_old: bool,
        ocr_req: bool,
        doc_date: str,
    ) -> None:
        raw_text = f"### {section_path}\n" + "\n".join(body_lines)
        safe_text, _ = privacy_guard.scrub_text(raw_text.strip())
        if not safe_text:
            return
        idx = len(cards) + 1
        cid_hash = hashlib.sha1(f"{source_label}:{section_path}:{idx}".encode("utf-8")).hexdigest()[:8]
        cards.append(
            RagCard(
                chunk_id=f"sec_{idx}_{cid_hash}",
                section_path=section_path,
                page_or_row=page_or_row,
                text=safe_text,
                doc_date=doc_date,
                doc_version=str(raw.get("schema_version") or "v1.0"),
                doc_type="structured_json",
                document_id=doc_id,
                sensitivity_tier=tier,
                is_older_version=is_old,
                ocr_required=ocr_req,
                redacted=("[REDACTED-" in safe_text),
            )
        )

    def _walk_section(section_label: str, node: Any, *, row_hint: str) -> None:
        if isinstance(node, list):
            for idx, item in enumerate(node, start=1):
                if isinstance(item, dict):
                    doc_id, tier, is_old, ocr_req, dt = _enrich_from_registry(item)
                    safe_item, tier, _ = privacy_guard.sanitize_json_node(item, inherited_tier=tier)
                    item_id = _first_scalar(safe_item, id_keys) or f"Item {idx}"
                    item_title = _first_scalar(safe_item, title_keys)
                    sub_path = (
                        f"{section_label} > {item_id}"
                        + (f" ({item_title[:70]})" if item_title and item_title != item_id else "")
                    )
                    _emit_card(
                        sub_path,
                        f"json:{row_hint}[{idx}]",
                        _render_value_lines(safe_item),
                        doc_id=doc_id,
                        tier=tier,
                        is_old=is_old,
                        ocr_req=ocr_req,
                        doc_date=dt,
                    )
                else:
                    safe_str, _ = privacy_guard.scrub_text(str(item))
                    _emit_card(
                        f"{section_label} > Item {idx}",
                        f"json:{row_hint}[{idx}]",
                        [safe_str],
                        doc_id=None,
                        tier="public_proposal_safe",
                        is_old=False,
                        ocr_req=False,
                        doc_date=default_date,
                    )
            return

        if isinstance(node, dict):
            doc_id, tier, is_old, ocr_req, dt = _enrich_from_registry(node)
            safe_dict, tier, _ = privacy_guard.sanitize_json_node(node, inherited_tier=tier)
            rendered = _render_value_lines(safe_dict)
            if sum(len(ln) + 1 for ln in rendered) <= max_chars:
                _emit_card(
                    section_label,
                    f"json:{row_hint}",
                    rendered,
                    doc_id=doc_id,
                    tier=tier,
                    is_old=is_old,
                    ocr_req=ocr_req,
                    doc_date=dt,
                )
                return
            scalar_lines: List[str] = []
            for child_k, child_v in safe_dict.items():
                if isinstance(child_v, (dict, list)):
                    _walk_section(f"{section_label} > {_human_label(child_k)}", child_v, row_hint=f"{row_hint}.{child_k}")
                elif child_v is not None and str(child_v).strip() != "":
                    scalar_lines.append(f"- {_human_label(child_k)}: {child_v}")
            if scalar_lines:
                _emit_card(
                    section_label,
                    f"json:{row_hint}",
                    scalar_lines,
                    doc_id=doc_id,
                    tier=tier,
                    is_old=is_old,
                    ocr_req=ocr_req,
                    doc_date=dt,
                )
            return

        if node is not None and str(node).strip():
            _emit_card(
                section_label,
                f"json:{row_hint}",
                [str(node)],
                doc_id=None,
                tier="public_proposal_safe",
                is_old=False,
                ocr_req=False,
                doc_date=default_date,
            )

    for top_k, top_v in raw.items():
        if top_k in skip_keys:
            continue
        _walk_section(_human_label(top_k), top_v, row_hint=top_k)
    return cards


def extract_document_cards(
    file_path: Path,
    *,
    root_dir: Path,
    source_label: str,
    privacy_guard: PrivacyGuard,
    parser: DocReader,
    doc_registry: Optional[Dict[str, Dict[str, Any]]] = None,
    meta: Optional[Dict[str, Any]] = None,
    doc_date: str = "",
    doc_version: str = "",
) -> List[RagCard]:
    """Unified card extractor dispatching `.json` trees and standard documents through PII sanitization."""
    if file_path.suffix.lower() == ".json":
        return extract_json_tree_cards(
            file_path,
            root_dir=root_dir,
            source_label=source_label,
            privacy_guard=privacy_guard,
            doc_registry=doc_registry,
        )

    front = meta or {}
    tier = privacy_guard.normalize_tier(str(front.get("sensitivity_tier") or "public_proposal_safe"))
    is_old = bool(front.get("is_older_version", False))
    doc_id = str(front.get("document_id") or "") or None
    parsed = parser.chunk_document(file_path)
    out: List[RagCard] = []
    for c in parsed:
        safe_txt, red_hits = privacy_guard.scrub_text(c.text)
        out.append(
            RagCard(
                chunk_id=c.chunk_id,
                section_path=c.section_path,
                page_or_row=c.page_or_row,
                text=safe_txt,
                doc_date=doc_date or None,
                doc_version=doc_version or None,
                doc_type=str(front.get("doc_type") or "general"),
                document_id=doc_id,
                sensitivity_tier=tier,
                is_older_version=is_old,
                ocr_required=False,
                redacted=red_hits > 0,
            )
        )
    return out


# ==============================================================================
# 2. Incremental SHA-256 Hybrid Indexer
# ==============================================================================

_EMBEDDER_CACHE: Dict[str, Any] = {}
_EMBEDDER_LOCK = threading.Lock()


def get_cached_embedder(model_name: str) -> Optional[Any]:
    """Thread-safe singleton cache for FastEmbed TextEmbedding instances (offline-first)."""
    with _EMBEDDER_LOCK:
        cached = _EMBEDDER_CACHE.get(model_name)
        if cached is not None:
            return cached if cached is not False else None
        try:
            from fastembed import TextEmbedding

            try:
                instance = TextEmbedding(model_name=model_name, local_files_only=True)
            except Exception:
                if os.environ.get("HF_HUB_OFFLINE") == "1":
                    raise
                instance = TextEmbedding(model_name=model_name)
            _EMBEDDER_CACHE[model_name] = instance
            return instance
        except Exception:
            _EMBEDDER_CACHE[model_name] = False
            return None


def _parse_frontmatter(text: str) -> Tuple[Dict[str, Any], str]:
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, flags=re.DOTALL)
    if not match:
        return {}, text
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        meta = {}
    return meta, match.group(2)


def compute_kb_signature(manifest: Dict[str, str], overrides: Dict[str, Any] | None = None) -> str:
    payload = json.dumps({"files": manifest, "overrides": overrides or {}}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _extract_version_and_date(file_path: Path, meta: Dict[str, Any], sample_text: str) -> Tuple[str, str]:
    version = str(meta.get("doc_version") or meta.get("version") or "").strip()
    if not version:
        m_id = re.search(r"\b[A-Z]{2,}-[A-Z0-9_-]*-(?:20\d{2})[-_]?(V\d+(?:\.\d+)?)\b", sample_text)
        m_ver = re.search(r"\b(?:version|ver\.?)\s*[:#|]?\s*(v?\d+(?:\.\d+)?)\b", sample_text, re.IGNORECASE)
        if m_id:
            version = m_id.group(1).lower()
        elif m_ver:
            raw_v = m_ver.group(1)
            version = raw_v if raw_v.lower().startswith("v") else f"v{raw_v}"
        else:
            m_fname = re.search(r"[._-](v\d+(?:\.\d+)?)\b", file_path.stem, re.IGNORECASE)
            version = m_fname.group(1).lower() if m_fname else "v1.0"

    eff_date = str(meta.get("effective_date") or meta.get("doc_date") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", eff_date):
        m_eff = re.search(r"EFFECTIVE\s+DATE\s*[:\-|]?\s*(\d{4}-\d{2}-\d{2})", sample_text, re.IGNORECASE)
        if m_eff:
            eff_date = m_eff.group(1)
        else:
            m_year = re.search(r"(20\d{2})", file_path.stem)
            if m_year:
                eff_date = f"{m_year.group(1)}-01-01"
            else:
                mtime = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc)
                eff_date = mtime.strftime("%Y-%m-%d")

    return version, eff_date


class KnowledgeSyncService:
    """Watches authoritative/ + historical/ (plus workspace RFPs) for PII-safe Hybrid RAG indexing."""

    def __init__(self, root_dir: Path, index_dir_override: Optional[Path] = None) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.kb_cfg = load_rag_settings(self.root_dir)
        paths = resolve_rag_paths(self.root_dir)
        sync_cfg = self.kb_cfg.get("sync") or {}

        self.sot_dir = paths["authoritative_dir"]
        self.kb_dir = paths["historical_dir"]
        self.index_dir = Path(index_dir_override).resolve() if index_dir_override else paths["index_dir"]
        self.ignore_suffixes: Tuple[str, ...] = tuple(
            str(s).lower() for s in sync_cfg.get("ignore_suffixes", [".template.md"])
        )
        exts = sync_cfg.get("supported_extensions") or [".json", ".pdf", ".docx", ".xlsx", ".md", ".txt"]
        self.supported_exts = {str(e).lower() for e in exts}
        self.manifest_file = self.index_dir / "manifest.json"
        self.chunks_file = self.index_dir / "chunks.json"
        self.dismiss_file = self.index_dir / "dismissed_sync.json"
        self.overrides_file = self.index_dir / "version_overrides.json"
        self.legacy_signature_file = self.index_dir / "index_signature.txt"
        self.context_json_file = self.index_dir / "company_context.json"
        self.context_md_file = self.index_dir / "company_context.md"
        from engines.qualifier.core.doc_reader import DocReader

        self.parser = DocReader(root_dir=self.root_dir)
        self.privacy = PrivacyGuard(self.root_dir)

    def load_version_overrides(self) -> Dict[str, Dict[str, Any]]:
        if not self.overrides_file.is_file():
            return {}
        try:
            data = json.loads(self.overrides_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def save_version_override(
        self,
        source_file: str,
        *,
        doc_version: Optional[str] = None,
        doc_date: Optional[str] = None,
        lifecycle_status: Optional[str] = None,
    ) -> Dict[str, Any]:
        self.index_dir.mkdir(parents=True, exist_ok=True)
        overrides = self.load_version_overrides()
        entry = dict(overrides.get(source_file) or {})
        if doc_version is not None:
            entry["doc_version"] = doc_version.strip()
        if doc_date is not None:
            entry["doc_date"] = doc_date.strip()
        if lifecycle_status is not None:
            norm = lifecycle_status.strip().lower()
            if norm not in {"active", "superseded", "archived"}:
                raise ValueError("lifecycle_status must be 'active', 'superseded', or 'archived'.")
            entry["lifecycle_status"] = norm
        overrides[source_file] = entry
        self.overrides_file.write_text(json.dumps(overrides, indent=2), encoding="utf-8")
        return entry

    def _compute_manifest_signature(self, manifest: Dict[str, str]) -> str:
        return compute_kb_signature(manifest, self.load_version_overrides())

    @staticmethod
    def _entry_meta(label: str, is_canonical: bool) -> Dict[str, Any]:
        bucket = "authoritative" if is_canonical else "historical"
        return {
            "source_file": label,
            "bucket": bucket,
            "filename": Path(label).name,
            "is_canonical": is_canonical,
        }

    def _load_manifest_payload(self) -> Tuple[Dict[str, str], str]:
        """Reads unified manifest.json (both new `{index_signature, files}` and legacy flat dicts)."""
        legacy_sig = (
            self.legacy_signature_file.read_text(encoding="utf-8").strip()
            if self.legacy_signature_file.is_file()
            else ""
        )
        if not self.manifest_file.exists():
            return {}, legacy_sig
        try:
            raw = json.loads(self.manifest_file.read_text(encoding="utf-8"))
        except Exception:
            return {}, legacy_sig
        if isinstance(raw, dict) and isinstance(raw.get("files"), dict):
            return dict(raw["files"]), str(raw.get("index_signature") or legacy_sig)
        return (raw if isinstance(raw, dict) else {}), legacy_sig

    def _load_manifest(self) -> Dict[str, str]:
        return self._load_manifest_payload()[0]

    def get_sync_status(self) -> Dict[str, Any]:
        self.kb_dir.mkdir(parents=True, exist_ok=True)
        self.sot_dir.mkdir(parents=True, exist_ok=True)
        old_manifest = self._load_manifest()
        files = self._collect_company_files()
        new_manifest: Dict[str, str] = {label: compute_sha256(path) for label, path, _ in files}
        signature = self._compute_manifest_signature(new_manifest)

        canonical_map = {label: is_can for label, _, is_can in files}
        added, modified, removed = [], [], []
        for label, sha in new_manifest.items():
            if label not in old_manifest:
                added.append(self._entry_meta(label, canonical_map[label]))
            elif old_manifest[label] != sha:
                modified.append(self._entry_meta(label, canonical_map[label]))
        for label in sorted(old_manifest.keys()):
            if label not in new_manifest:
                removed.append(self._entry_meta(label, label.startswith(("authoritative/", "source_of_truth/"))))

        context_compiled = False
        context_compiled_at: Optional[str] = None
        if self.context_json_file.is_file() and self.context_md_file.is_file():
            try:
                ctx_meta = json.loads(self.context_json_file.read_text(encoding="utf-8"))
                context_compiled_at = ctx_meta.get("compiled_at")
                context_compiled = ctx_meta.get("manifest_signature") == signature
            except Exception:
                context_compiled = False

        index_missing = bool(files) and not self.chunks_file.is_file()
        files_changed = bool(added or modified or removed)
        context_stale = bool(files) and not context_compiled
        out_of_sync = index_missing or files_changed or context_stale

        dismissed = False
        if out_of_sync and self.dismiss_file.is_file():
            try:
                dismissed = json.loads(self.dismiss_file.read_text(encoding="utf-8")).get("signature") == signature
            except Exception:
                dismissed = False

        return {
            "out_of_sync": out_of_sync,
            "files_changed": files_changed,
            "context_compiled": context_compiled,
            "context_compiled_at": context_compiled_at,
            "added": added,
            "modified": modified,
            "removed": removed,
            "signature": signature,
            "dismissed": dismissed,
            "indexed_files": len(files),
        }

    def dismiss_pending_sync(self, signature: Optional[str] = None) -> Dict[str, Any]:
        self.index_dir.mkdir(parents=True, exist_ok=True)
        sig = signature or self.get_sync_status()["signature"]
        self.dismiss_file.write_text(json.dumps({"signature": sig}, indent=2), encoding="utf-8")
        return {"status": "dismissed", "signature": sig}

    def _get_embedder(self) -> Optional[Any]:
        model_name = self.kb_cfg.get("embeddings", {}).get("model_name", "BAAI/bge-small-en-v1.5")
        return get_cached_embedder(model_name)

    def _is_indexable(self, path: Path) -> bool:
        if not path.is_file() or path.name.startswith("."):
            return False
        lower = path.name.lower()
        if any(lower.endswith(suf) for suf in self.ignore_suffixes):
            return False
        return path.suffix.lower() in self.supported_exts

    def _collect_company_files(self) -> List[Tuple[str, Path, bool]]:
        collected: List[Tuple[str, Path, bool]] = []
        for folder, prefix, is_can in ((self.sot_dir, "authoritative", True), (self.kb_dir, "historical", False)):
            if not folder.is_dir():
                continue
            for p in sorted(folder.rglob("*")):
                rel_parts = p.relative_to(folder).parts
                if any(part.startswith(".") for part in rel_parts):
                    continue
                if self._is_indexable(p):
                    collected.append((f"{prefix}/{'/'.join(rel_parts)}", p, is_can))
        return collected

    def sync_once(
        self,
        force: bool = False,
        progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        self.kb_dir.mkdir(parents=True, exist_ok=True)
        self.sot_dir.mkdir(parents=True, exist_ok=True)
        self.index_dir.mkdir(parents=True, exist_ok=True)

        def emit(payload: Dict[str, Any]) -> None:
            if progress_cb is not None:
                try:
                    progress_cb(payload)
                except Exception:
                    pass

        emit({"step": "scan", "progress_pct": 10, "message": "Scanning company knowledge documents & sensitivity policies..."})
        old_manifest, saved_index_sig = ({}, "") if force else self._load_manifest_payload()
        files = self._collect_company_files()
        new_manifest: Dict[str, str] = {label: compute_sha256(path) for label, path, _ in files}
        signature = self._compute_manifest_signature(new_manifest)

        if not force and new_manifest == old_manifest and saved_index_sig == signature and self.chunks_file.exists():
            emit({"step": "scan", "progress_pct": 75, "files_done": len(files), "files_total": len(files), "message": "Documents unchanged — reusing search index."})
            return {"status": "up_to_date", "indexed_files": len(files), "chunks": 0, "manifest_signature": signature}

        all_records = self._chunk_files(files, progress_cb=emit)
        emit({"step": "index", "progress_pct": 55, "files_done": len(files), "files_total": len(files), "chunks_total": len(all_records), "message": f"Indexing {len(all_records)} PII-scrubbed knowledge cards..."})
        self.chunks_file.write_text(json.dumps(all_records, indent=2, ensure_ascii=False), encoding="utf-8")
        vector_indexed = self._build_lancedb_index(all_records)
        self.manifest_file.write_text(
            json.dumps({"index_signature": signature, "files": new_manifest}, indent=2),
            encoding="utf-8",
        )
        if self.legacy_signature_file.is_file():
            self.legacy_signature_file.unlink()
        if self.dismiss_file.is_file():
            self.dismiss_file.unlink()
        emit({"step": "index", "progress_pct": 75, "files_done": len(files), "files_total": len(files), "chunks_total": len(all_records), "message": "Search indexes saved cleanly."})
        return {"status": "indexed", "indexed_files": len(files), "total_chunks": len(all_records), "vector_index_active": vector_indexed, "manifest_signature": signature}

    def sync_workspace_rfp(self, rfp_id: str, force: bool = False) -> Dict[str, Any]:
        from engines.qualifier.core.doc_reader import DocReader

        ws_dir = (self.root_dir / "workspaces" / rfp_id).resolve()
        parsed_md = DocReader.resolve_cached_markdown_path(ws_dir)
        if parsed_md is None or not parsed_md.is_file():
            return {"status": "missing_parsed_rfp", "indexed_files": 0, "total_chunks": 0}
        ws_index = ws_dir / ".index"
        ws_index.mkdir(parents=True, exist_ok=True)
        manifest_path, chunks_path = ws_index / "manifest.json", ws_index / "chunks.json"
        file_hash = compute_sha256(parsed_md)
        if not force and manifest_path.is_file() and chunks_path.is_file():
            try:
                if json.loads(manifest_path.read_text(encoding="utf-8")).get("00_parsed_rfp.md") == file_hash:
                    return {"status": "up_to_date", "indexed_files": 1, "chunks": 0}
            except Exception:
                pass
        records = self._chunk_files([("00_parsed_rfp.md", parsed_md, False)])
        chunks_path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
        vector_indexed = self._build_lancedb_index(records, target_index_dir=ws_index)
        manifest_path.write_text(json.dumps({"00_parsed_rfp.md": file_hash}, indent=2), encoding="utf-8")
        return {"status": "indexed", "indexed_files": 1, "total_chunks": len(records), "vector_index_active": vector_indexed}

    def _chunk_files(
        self,
        files: List[Tuple[str, Path, bool]],
        progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> List[Dict[str, Any]]:
        all_records: List[Dict[str, Any]] = []
        overrides = self.load_version_overrides()
        doc_registry = load_doc_registry_lookup([self.sot_dir, self.kb_dir])
        total_files = len(files)

        for file_idx, (label, file_path, default_canonical) in enumerate(files, start=1):
            if progress_cb is not None and total_files > 0:
                progress_cb({
                    "step": "parse",
                    "progress_pct": 15 + int((file_idx - 1) / total_files * 35),
                    "current_file": file_path.name,
                    "files_done": file_idx - 1,
                    "files_total": total_files,
                    "chunks_total": len(all_records),
                    "message": f"Parsing {file_path.name} ({file_idx}/{total_files})...",
                })
            meta: Dict[str, Any] = {}
            if file_path.suffix.lower() == ".md":
                meta, _ = _parse_frontmatter(file_path.read_text(encoding="utf-8", errors="replace"))

            is_canonical = bool(default_canonical)
            bucket = "authoritative" if default_canonical else "historical"
            cards = extract_document_cards(
                file_path,
                root_dir=self.root_dir,
                source_label=label,
                privacy_guard=self.privacy,
                parser=self.parser,
                doc_registry=doc_registry,
                meta=meta,
            )
            sample_text = "\n".join(c.text for c in cards[:5])
            default_ver, default_date = _extract_version_and_date(file_path, meta, sample_text)
            lifecycle_status = str(meta.get("lifecycle_status") or "active").strip().lower()
            ov = overrides.get(label) or {}
            if ov.get("doc_version"):
                default_ver = str(ov["doc_version"])
            if ov.get("doc_date"):
                default_date = str(ov["doc_date"])
            if ov.get("lifecycle_status"):
                lifecycle_status = str(ov["lifecycle_status"]).lower()

            for idx, card in enumerate(cards):
                doc_date = card.doc_date or default_date
                doc_version = card.doc_version or default_ver
                eff_status = "superseded" if (lifecycle_status == "superseded") else lifecycle_status
                checksum = hashlib.sha256(card.text.encode("utf-8")).hexdigest()
                all_records.append(
                    {
                        "chunk_id": f"{label}::{card.chunk_id}",
                        "chunk_index": idx,
                        "source_file": label,
                        "bucket": bucket,
                        "authority_tier": bucket,
                        "section_path": card.section_path,
                        "page_or_row": card.page_or_row,
                        "text": card.text,
                        "checksum": checksum,
                        "doc_date": doc_date,
                        "doc_version": doc_version,
                        "lifecycle_status": eff_status,
                        "doc_type": card.doc_type,
                        "document_id": card.document_id,
                        "sensitivity_tier": card.sensitivity_tier,
                        "is_older_version": card.is_older_version,
                        "ocr_required": card.ocr_required,
                        "redacted": card.redacted,
                        "is_canonical": is_canonical,
                    }
                )
            if progress_cb is not None and total_files > 0:
                progress_cb({
                    "step": "parse",
                    "progress_pct": 15 + int(file_idx / total_files * 35),
                    "current_file": file_path.name,
                    "files_done": file_idx,
                    "files_total": total_files,
                    "chunks_total": len(all_records),
                    "message": f"Extracted {len(cards)} PII-scrubbed section(s) from {file_path.name}.",
                })
        return all_records

    def _build_lancedb_index(self, records: List[Dict[str, Any]], target_index_dir: Optional[Path] = None) -> bool:
        if not records:
            return False
        embedder = self._get_embedder()
        if embedder is None:
            return False
        dest_dir = target_index_dir or self.index_dir
        try:
            import lancedb

            vectors = [vec.tolist() for vec in embedder.embed([r["text"] for r in records])]
            rows = [{**rec, "vector": vec} for rec, vec in zip(records, vectors)]
            db = lancedb.connect(str(dest_dir / "lancedb"))
            db.create_table("kb_chunks", data=rows, mode="overwrite")
            return True
        except Exception:
            return False


# ==============================================================================
# 3. Async Sync Job Runner, History & Bucket Inventory
# ==============================================================================

_SYNC_LOCK = threading.Lock()
_DEFAULT_STEPS = [
    {"id": "scan", "label": "Scan & Version Check", "detail": "Review uploaded documents and sensitivity metadata", "status": "pending"},
    {"id": "parse", "label": "Extract Document Sections", "detail": "Parse JSON trees, tables, headings & redact PII", "status": "pending"},
    {"id": "index", "label": "Index Knowledge Search", "detail": "Build semantic and keyword search indexes", "status": "pending"},
    {"id": "compile", "label": "Update Company Profile", "detail": "Refresh company summary & qualification guardrails", "status": "pending"},
]
_SYNC_JOB: Dict[str, Any] = {
    "job_id": None,
    "status": "idle",
    "progress_pct": 0,
    "current_step": None,
    "steps": copy.deepcopy(_DEFAULT_STEPS),
    "current_file": None,
    "files_done": 0,
    "files_total": 0,
    "chunks_total": 0,
    "message": "Ready to sync company knowledge base.",
    "started_at": None,
    "completed_at": None,
    "duration_ms": 0,
    "result": None,
    "error": None,
}


def snapshot_sync_job() -> dict:
    with _SYNC_LOCK:
        return copy.deepcopy(_SYNC_JOB)


def _update_sync_job(
    *,
    step: Optional[str] = None,
    progress_pct: Optional[int] = None,
    current_file: Optional[str] = None,
    files_done: Optional[int] = None,
    files_total: Optional[int] = None,
    chunks_total: Optional[int] = None,
    message: Optional[str] = None,
) -> None:
    order = ["scan", "parse", "index", "compile"]
    with _SYNC_LOCK:
        if progress_pct is not None:
            _SYNC_JOB["progress_pct"] = max(0, min(100, int(progress_pct)))
        if current_file is not None:
            _SYNC_JOB["current_file"] = current_file
        if files_done is not None:
            _SYNC_JOB["files_done"] = int(files_done)
        if files_total is not None:
            _SYNC_JOB["files_total"] = int(files_total)
        if chunks_total is not None:
            _SYNC_JOB["chunks_total"] = int(chunks_total)
        if message is not None:
            _SYNC_JOB["message"] = message
        if step and step in order:
            _SYNC_JOB["current_step"] = step
            target_idx = order.index(step)
            for idx, st in enumerate(_SYNC_JOB["steps"]):
                st["status"] = "done" if idx < target_idx else ("running" if idx == target_idx else "pending")


def _history_file_path(root_dir: Path) -> Path:
    return KnowledgeSyncService(root_dir=root_dir).index_dir / "sync_history.json"


def load_sync_history(root_dir: Path) -> List[dict]:
    data = read_json_safe(_history_file_path(root_dir), default=[])
    return data if isinstance(data, list) else []


def _append_sync_history(root_dir: Path, entry: dict) -> None:
    runs = load_sync_history(root_dir)
    runs.insert(0, entry)
    atomic_write_json(_history_file_path(root_dir), runs[:30])


def run_sync_pipeline(root_dir: Path, force: bool = False) -> dict:
    from engines.rag.core.company_context import CompanyContextCompiler

    t0 = time.perf_counter()
    service = KnowledgeSyncService(root_dir=root_dir)
    pre_status = service.get_sync_status()
    changed_files = {
        "added": [x.get("filename") for x in (pre_status.get("added") or [])],
        "modified": [x.get("filename") for x in (pre_status.get("modified") or [])],
        "removed": [x.get("filename") for x in (pre_status.get("removed") or [])],
    }
    try:
        stats = service.sync_once(
            force=force,
            progress_cb=lambda ev: _update_sync_job(
                step=ev.get("step"),
                progress_pct=ev.get("progress_pct"),
                current_file=ev.get("current_file"),
                files_done=ev.get("files_done"),
                files_total=ev.get("files_total"),
                chunks_total=ev.get("chunks_total"),
                message=ev.get("message"),
            ),
        )
        _update_sync_job(
            step="compile",
            progress_pct=82,
            chunks_total=stats.get("total_chunks") or _SYNC_JOB.get("chunks_total", 0),
            message="Updating company profile summary & sensitivity guardrails...",
        )
        compiled = CompanyContextCompiler(root_dir=root_dir).compile(force=force)
        stats["context_compiled"] = bool(compiled.get("company_name"))
        stats["company_name"] = compiled.get("company_name")
        stats["compilation_mode"] = compiled.get("compilation_mode")
        stats["exclusions_count"] = len(compiled.get("explicit_exclusions") or [])
        stats["red_flag_rules_count"] = len((compiled.get("commercial_boundaries") or {}).get("red_flag_rules") or [])
        stats["sync_status"] = service.get_sync_status()

        duration_ms = int((time.perf_counter() - t0) * 1000)
        completed_at = datetime.now(timezone.utc).isoformat()
        summary_msg = (
            f"Knowledge Base updated for {stats.get('company_name') or 'company'} "
            f"({stats.get('indexed_files', 0)} file(s), {compiled.get('total_chunks', 0)} section(s), "
            f"{stats['exclusions_count']} policy guardrail(s))."
        )
        with _SYNC_LOCK:
            _SYNC_JOB.update({
                "status": "completed",
                "progress_pct": 100,
                "current_step": "compile",
                "current_file": None,
                "completed_at": completed_at,
                "duration_ms": duration_ms,
                "message": summary_msg,
                "result": copy.deepcopy(stats),
            })
            for st in _SYNC_JOB["steps"]:
                st["status"] = "done"
            history_record = {
                "job_id": _SYNC_JOB.get("job_id") or f"kbsync_{uuid.uuid4().hex[:8]}",
                "status": "completed",
                "completed_at": completed_at,
                "duration_ms": duration_ms,
                "company_name": stats.get("company_name"),
                "compilation_mode": stats.get("compilation_mode"),
                "indexed_files": stats.get("indexed_files", 0),
                "total_chunks": compiled.get("total_chunks", 0),
                "exclusions_count": stats["exclusions_count"],
                "red_flag_rules_count": stats["red_flag_rules_count"],
                "changed_files": changed_files,
                "force_rebuild": force,
                "summary": summary_msg,
                "steps": copy.deepcopy(_SYNC_JOB["steps"]),
            }
        _append_sync_history(root_dir, history_record)
        return stats
    except Exception as exc:
        duration_ms = int((time.perf_counter() - t0) * 1000)
        completed_at = datetime.now(timezone.utc).isoformat()
        with _SYNC_LOCK:
            _SYNC_JOB.update({"status": "failed", "completed_at": completed_at, "duration_ms": duration_ms, "error": str(exc), "message": f"Update failed: {exc}"})
            cur = _SYNC_JOB.get("current_step")
            for st in _SYNC_JOB["steps"]:
                if st["id"] == cur or st["status"] == "running":
                    st["status"] = "error"
            history_record = {
                "job_id": _SYNC_JOB.get("job_id") or f"kbsync_{uuid.uuid4().hex[:8]}",
                "status": "failed",
                "completed_at": completed_at,
                "duration_ms": duration_ms,
                "changed_files": changed_files,
                "force_rebuild": force,
                "summary": f"Update failed: {exc}",
                "steps": copy.deepcopy(_SYNC_JOB["steps"]),
            }
        _append_sync_history(root_dir, history_record)
        raise


def start_sync_job(root_dir: Path, force: bool = False, async_run: bool = False) -> dict:
    with _SYNC_LOCK:
        if _SYNC_JOB["status"] == "running":
            return {"status": "already_running", "job": copy.deepcopy(_SYNC_JOB)}
        _SYNC_JOB.update({
            "job_id": f"kbsync_{uuid.uuid4().hex[:10]}",
            "status": "running",
            "progress_pct": 5,
            "current_step": "scan",
            "steps": copy.deepcopy(_DEFAULT_STEPS),
            "current_file": None,
            "files_done": 0,
            "files_total": 0,
            "chunks_total": 0,
            "message": "Starting company knowledge base sync..." + (" (force rebuild)" if force else ""),
            "started_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None,
            "duration_ms": 0,
            "result": None,
            "error": None,
        })
        _SYNC_JOB["steps"][0]["status"] = "running"
        snapshot = copy.deepcopy(_SYNC_JOB)

    if async_run:
        threading.Thread(target=lambda: _safe_sync_thread(root_dir, force), name="kb-sync-worker", daemon=True).start()
        return {"status": "started", "job": snapshot}
    return run_sync_pipeline(root_dir, force=force)


def _safe_sync_thread(root_dir: Path, force: bool) -> None:
    try:
        run_sync_pipeline(root_dir, force=force)
    except Exception:
        pass


def normalize_kb_bucket(root_dir: Path, bucket: str) -> Tuple[str, Path, bool]:
    key = (bucket or "").strip().lower()
    sync = KnowledgeSyncService(root_dir=root_dir)
    if key in {"authoritative", "source_of_truth"}:
        return "authoritative", sync.sot_dir, True
    if key in {"historical", "knowledge_base"}:
        return "historical", sync.kb_dir, False
    raise ValueError("Folder selection must be 'authoritative' or 'historical'.")


def scan_kb_bucket(bucket_dir: Path, bucket_name: str, is_canonical: bool, chunk_meta: Dict[str, dict], overrides: Dict[str, dict]) -> List[dict]:
    if not bucket_dir.is_dir():
        return []
    entries: List[dict] = []
    for p in sorted(bucket_dir.rglob("*")):
        if not p.is_file() or p.name.startswith("."):
            continue
        stat = p.stat()
        rel = str(p.relative_to(bucket_dir)).replace("\\", "/")
        label = f"{bucket_name}/{rel}"
        cmeta = chunk_meta.get(label, {})
        ov = overrides.get(label, {})
        entries.append({
            "bucket": bucket_name,
            "source_file": label,
            "relative_path": rel,
            "filename": p.name,
            "extension": p.suffix.lower(),
            "size_bytes": stat.st_size,
            "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            "is_canonical": is_canonical,
            "doc_version": ov.get("doc_version") or cmeta.get("doc_version") or "v1.0",
            "doc_date": ov.get("doc_date") or cmeta.get("doc_date") or "",
            "lifecycle_status": ov.get("lifecycle_status") or cmeta.get("lifecycle_status") or "active",
        })
    return entries


def list_all_kb_files(root_dir: Path) -> dict:
    from engines.rag.core.company_context import load_company_context_json

    sync = KnowledgeSyncService(root_dir=root_dir)
    overrides = sync.load_version_overrides()
    chunk_meta: Dict[str, dict] = {}
    chunks = read_json_safe(sync.chunks_file, default=[])
    if isinstance(chunks, list):
        for rec in chunks:
            sf = str(rec.get("source_file") or "")
            if sf and sf not in chunk_meta:
                chunk_meta[sf] = {
                    "doc_version": rec.get("doc_version"),
                    "doc_date": rec.get("doc_date"),
                    "lifecycle_status": rec.get("lifecycle_status") or "active",
                }
    auth_files = scan_kb_bucket(sync.sot_dir, "authoritative", True, chunk_meta, overrides)
    hist_files = scan_kb_bucket(sync.kb_dir, "historical", False, chunk_meta, overrides)
    ctx = load_company_context_json(root_dir)
    return {
        "authoritative": auth_files,
        "historical": hist_files,
        "total_files": len(auth_files) + len(hist_files),
        "last_updated": ctx.get("compiled_at") or sync.get_sync_status().get("context_compiled_at"),
    }
