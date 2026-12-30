"""Changes to company knowledge: suggested, reviewed by an admin, then applied.

A suggestion holds a list of JSON-Patch-style changes ({"op": "add" | "replace" | "remove", "path": JSON pointer,
"value": ...}) and optional attached files. Each attachment carries its evidence record (title, category,
sensitivity, ...) and a placeholder reference, `NEW-1`, `NEW-2`, ..., that the changes may use as an evidence
id. Evidence ids and file names are assigned when the suggestion is applied, so pending suggestions never clash.

A Gate 1 answer is free text, so it may arrive with no change: then it carries only the note, and the admin
supplies the changes when approving. Nothing changes company knowledge until an admin approves: the changes are
re-applied to the latest pack, attachments move into the evidence folder, the pack is saved as a new version
(previous kept), audited, and the knowledge rebuilt. A rejection deletes the attachments and is audited too.
"""

from __future__ import annotations

import copy
import re
import shutil
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.knowledge.build import build_knowledge
from engines.knowledge.pack import PackError, audit, get_pointer, load_pack, now_iso, path, save_pack, validate_pack
from server.shared.io import atomic_write_json, read_json_safe

OPERATIONS = ("add", "replace", "remove")
PLACEHOLDER = re.compile(r"^NEW-(\d+)$")
_LOCK = threading.RLock()


# ------------------------------------------------------------------ changes

def apply_change(pack: Dict[str, Any], change: Dict[str, Any]) -> Dict[str, Any]:
    """Returns a copy of the pack with the change applied. Raises ValueError for a bad change."""
    op, pointer = change.get("op"), str(change.get("path", ""))
    if op not in OPERATIONS:
        raise ValueError(f"op must be one of {OPERATIONS}")
    parts = [p.replace("~1", "/").replace("~0", "~") for p in pointer.split("/")[1:]]
    if not pointer.startswith("/") or not parts or parts[0] == "meta":
        raise ValueError("path must be a JSON pointer into the pack (meta is managed by the engine)")
    if op != "remove" and "value" not in change:
        raise ValueError(f"'{op}' needs a value")
    updated = copy.deepcopy(pack)
    try:
        parent = updated
        for idx, part in enumerate(parts[:-1]):
            if isinstance(parent, list):
                parent = parent[int(part)]
            elif part not in parent and op == "add" and idx == len(parts) - 2 and parts[-1] == "-":
                parent[part] = []
                parent = parent[part]
            else:
                parent = parent[part]
        last = parts[-1]
        if isinstance(parent, list):
            if op == "add":
                parent.insert(len(parent) if last == "-" else int(last), change["value"])
            elif op == "replace":
                parent[int(last)] = change["value"]
            else:
                del parent[int(last)]
        else:
            if op != "add" and last not in parent:
                raise KeyError(last)
            if op == "remove":
                del parent[last]
            else:
                parent[last] = change["value"]
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise ValueError(f"path not found: {pointer}") from exc
    return updated


def _clean(change: Dict[str, Any]) -> Dict[str, Any]:
    return {k: change[k] for k in ("op", "path", "value") if k in change}


def _replace_placeholders(node: Any, ids: Dict[str, str]) -> Any:
    if isinstance(node, dict):
        return {k: _replace_placeholders(v, ids) for k, v in node.items()}
    if isinstance(node, list):
        return [_replace_placeholders(v, ids) for v in node]
    return ids.get(node, node) if isinstance(node, str) else node


def _next_evidence_numbers(pack: Dict[str, Any], count: int) -> List[str]:
    used = [int(e["evidence_id"][2:]) for e in pack["evidence"]]
    start = max(used, default=0) + 1
    return [f"E-{n:03d}" for n in range(start, start + count)]


def _materialize(pack: Dict[str, Any], changes: List[Dict[str, Any]], attachments: List[Dict[str, Any]]
                 ) -> tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """The pack after the changes, with attachments added as evidence records (ids and file names assigned),
    plus where each attachment's file goes. Raises ValueError (bad change) or PackError (invalid result)."""
    ids = dict(zip((a["ref"] for a in attachments), _next_evidence_numbers(pack, len(attachments))))
    updated, placed = pack, []
    for attachment in attachments:
        evidence_id = ids[attachment["ref"]]
        file_name = f"{evidence_id}_{attachment['file_name']}"
        record = {**attachment["record"], "evidence_id": evidence_id, "file_name": file_name}
        updated = apply_change(updated, {"op": "add", "path": "/evidence/-", "value": record})
        placed.append({"ref": attachment["ref"], "evidence_id": evidence_id, "stored": attachment["stored"], "file_name": file_name})
    for change in changes:
        updated = apply_change(updated, _replace_placeholders(change, ids))
    errors = validate_pack(updated)
    if errors:
        raise PackError(errors)
    return updated, placed


# ------------------------------------------------------------------ storage

def _load() -> List[Dict[str, Any]]:
    return read_json_safe(path("suggestions_file"), []) or []


def _save(suggestions: List[Dict[str, Any]]) -> None:
    atomic_write_json(path("suggestions_file"), suggestions)


def list_suggestions(status: Optional[str] = None) -> List[Dict[str, Any]]:
    return [s for s in _load() if status is None or s["status"] == status]


def safe_file_name(name: str) -> str:
    """A file name safe for any OS: letters, digits, dot, dash and underscore only."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(str(name or "file")).name).strip("._") or "file"
    return stem[-120:]


# ------------------------------------------------------------------ suggest, approve, reject

def create_suggestion(changes: Optional[List[Dict[str, Any]]] = None, *, author: str,
                      attachments: Optional[List[Dict[str, Any]]] = None, rfp_id: Optional[str] = None,
                      requirement: Optional[str] = None, note: Optional[str] = None) -> Dict[str, Any]:
    """Queues changes (or, without any, a note) for admin review.

    `attachments`: [{"source": Path of the uploaded file, "file_name": original name, "record": evidence fields
    without evidence_id / file_name}], referenced in the changes as NEW-1, NEW-2, ... in this order.
    Raises ValueError (bad change, or nothing to review) or PackError (the result would be invalid)."""
    changes = [_clean(c) for c in changes or []]
    attachments = attachments or []
    if not changes and not attachments and not (note or "").strip():
        raise ValueError("a suggestion needs a change, an attachment or a note")
    suggestion_id = f"S-{uuid.uuid4().hex[:8]}"
    staged = [{"ref": f"NEW-{i}", "file_name": safe_file_name(a["file_name"]), "record": dict(a["record"]),
               "stored": f"{suggestion_id}/{i}_{safe_file_name(a['file_name'])}"} for i, a in enumerate(attachments, 1)]
    pack = load_pack()
    _materialize(pack, changes, staged)  # validates the result now; ids are assigned again at approval
    for attachment, item in zip(attachments, staged):
        target = path("pending_dir") / item["stored"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(attachment["source"], target)
    suggestion = {
        "id": suggestion_id, "status": "pending", "created_at": now_iso(), "author": author,
        "changes": changes,
        "current_values": [get_pointer(pack, c["path"]) if c["op"] != "add" else None for c in changes],
        "attachments": staged,
        "base_pack_version": pack["meta"]["pack_version"],
        "rfp_id": rfp_id, "requirement": requirement, "note": note,
    }
    with _LOCK:
        _save(_load() + [suggestion])
    audit("suggestion.created", author, suggestion_id=suggestion_id, paths=[c["path"] for c in changes],
          attachments=len(staged), rfp_id=rfp_id)
    return suggestion


def _pending(suggestions: List[Dict[str, Any]], suggestion_id: str) -> Dict[str, Any]:
    target = next((s for s in suggestions if s["id"] == suggestion_id), None)
    if target is None:
        raise KeyError(suggestion_id)
    if target["status"] != "pending":
        raise ValueError(f"suggestion {suggestion_id} is already {target['status']}")
    return target


def approve_suggestion(suggestion_id: str, *, actor: str, changes: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Applies the changes (the suggestion's own, or `changes` from the admin) and attachments to the latest
    pack, saves a new version and rebuilds the knowledge."""
    with _LOCK:
        suggestions = _load()
        target = _pending(suggestions, suggestion_id)
        applied = [_clean(c) for c in changes] if changes else target["changes"]
        if not applied and not target["attachments"]:
            raise ValueError(f"suggestion {suggestion_id} has no change; supply one to approve it")
        updated, placed = _materialize(load_pack(), applied, target["attachments"])
        evidence_dir = path("evidence_dir")
        evidence_dir.mkdir(parents=True, exist_ok=True)
        for item in placed:
            shutil.copyfile(path("pending_dir") / item["stored"], evidence_dir / item["file_name"])
        version = save_pack(updated, actor=actor, reason=f"suggestion {suggestion_id}")
        target.update(status="approved", decided_by=actor, decided_at=now_iso(), decision_reason=None,
                      pack_version=version, changes=applied,
                      evidence_ids={item["ref"]: item["evidence_id"] for item in placed})
        _save(suggestions)
        shutil.rmtree(path("pending_dir") / suggestion_id, ignore_errors=True)
    audit("suggestion.approved", actor, suggestion_id=suggestion_id, pack_version=version)
    return {"suggestion": target, "build": build_knowledge(actor=actor)}


def reject_suggestion(suggestion_id: str, *, actor: str, reason: str = "") -> Dict[str, Any]:
    clean_reason = (reason or "").strip() or None
    with _LOCK:
        suggestions = _load()
        target = _pending(suggestions, suggestion_id)
        target.update(status="rejected", decided_by=actor, decided_at=now_iso(), decision_reason=clean_reason)
        _save(suggestions)
        shutil.rmtree(path("pending_dir") / suggestion_id, ignore_errors=True)
    audit("suggestion.rejected", actor, suggestion_id=suggestion_id, reason=clean_reason)
    return target
