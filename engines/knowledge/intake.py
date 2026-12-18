"""Adding knowledge: the record types an admin can add (forms come from the schema), reading an attached
file locally, and the optional AI pre-fill of a record from that file.

The AI only proposes values. They are checked against the schema and returned for the admin to review;
nothing is saved here. Which files may be sent to the LLM is set by `intake.ai_prefill` in the config:
restricted files never are, and personal data is removed from the text first.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Optional

import jsonschema

from engines.knowledge.pack import REPO_ROOT, config, get_path, load_pack, load_schema

PREFILL_LEVELS = {"off": [], "public": ["public"], "public_and_internal": ["public", "internal"]}
TEXT_SUFFIXES = {".txt", ".md", ".csv", ".json"}


# ------------------------------------------------------------------ record types (forms)

def _strip_extensions(node: Any) -> Any:
    """The schema without the engine's x-* annotations (what a form or an LLM needs)."""
    if isinstance(node, dict):
        return {k: _strip_extensions(v) for k, v in node.items() if not k.startswith("x-")}
    if isinstance(node, list):
        return [_strip_extensions(v) for v in node]
    return node


def _inline_refs(node: Any, defs: Dict[str, Any]) -> Any:
    if isinstance(node, dict):
        if "$ref" in node and node["$ref"].startswith("#/$defs/"):
            return _inline_refs(defs[node["$ref"].split("/")[-1]], defs)
        return {k: _inline_refs(v, defs) for k, v in node.items()}
    if isinstance(node, list):
        return [_inline_refs(v, defs) for v in node]
    return node


def record_types(pack: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Every list of records in the schema: where new records go, the key field and the record's schema."""
    pack = pack or load_pack()
    schema = load_schema(pack["meta"]["schema_version"])
    defs = schema.get("$defs", {})
    found: List[Dict[str, Any]] = []

    def walk(node: Dict[str, Any], pointer: str) -> None:
        items = node.get("items")
        if node.get("type") == "array" and isinstance(items, dict) and items.get("type") == "object":
            found.append({
                "section": pointer.strip("/").replace("/", "."),
                "add_path": f"{pointer}/-",
                "key": node.get("x-key"),
                "description": node.get("description") or items.get("description"),
                "records": len(get_path(pack, pointer.strip("/").replace("/", ".")) or []),
                "schema": _strip_extensions(_inline_refs(items, defs)),
            })
            return
        for key, sub in (node.get("properties") or {}).items():
            if key != "meta":
                walk(sub, f"{pointer}/{key}")

    walk(schema, "")
    return found


def record_type(section: str) -> Dict[str, Any]:
    match = next((t for t in record_types() if t["section"] == section), None)
    if match is None:
        raise KeyError(f"unknown section: {section}")
    return match


def record_errors(section: str, record: Dict[str, Any]) -> List[str]:
    """Schema errors in one record (an empty list means it fits the section)."""
    validator = jsonschema.Draft202012Validator(record_type(section)["schema"])
    return [f"/{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in validator.iter_errors(record)]


# ------------------------------------------------------------------ files

def extract_text(file_path: Path) -> str:
    """The text of a document, read locally (no network). Scans without a text layer give ''."""
    file_path = Path(file_path)
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        import fitz

        with fitz.open(file_path) as doc:
            return "\n".join(page.get_text() for page in doc).strip()
    if suffix == ".docx":
        import docx

        document = docx.Document(str(file_path))
        lines = [p.text for p in document.paragraphs]
        lines += [" | ".join(cell.text for cell in row.cells) for table in document.tables for row in table.rows]
        return "\n".join(line for line in lines if line.strip())
    if suffix == ".xlsx":
        import openpyxl

        workbook = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        try:
            return "\n".join(" | ".join("" if v is None else str(v) for v in row)
                             for sheet in workbook.worksheets for row in sheet.iter_rows(values_only=True) if any(v is not None for v in row))
        finally:
            workbook.close()
    if suffix in TEXT_SUFFIXES:
        return file_path.read_text(encoding="utf-8", errors="replace")
    return ""  # images and other formats: no local text


def check_attachment(file_name: str, size: int) -> None:
    """Raises ValueError when the file type or size is not accepted."""
    settings = config()["intake"]
    suffix = Path(file_name).suffix.lower()
    if suffix not in settings["allowed_extensions"]:
        raise ValueError(f"file type {suffix or '(none)'} not accepted; allowed: {', '.join(settings['allowed_extensions'])}")
    if size > int(settings["max_attachment_mb"]) * 1024 * 1024:
        raise ValueError(f"file is larger than {settings['max_attachment_mb']} MB")


def remove_personal_data(text: str) -> str:
    for pattern in config()["privacy"]["pii_patterns"].values():
        text = re.sub(pattern, "[redacted]", text)
    return text


# ------------------------------------------------------------------ AI pre-fill

def _default_llm(system: str, user: str) -> str:
    from server.llm.groq_client import GroqClient, resolve_groq_model

    settings = config()["intake"]
    model = settings.get("model") or resolve_groq_model(REPO_ROOT, "default_model")
    client = GroqClient(REPO_ROOT, model=model)
    if not client.is_configured():
        raise RuntimeError("GROQ_API_KEY is not configured")
    completion = client.complete([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                 temperature=float(settings["temperature"]), max_tokens=int(settings["max_output_tokens"]),
                                 json_mode=True)
    return completion.content


def prefill(section: str, file_path: Path, *, sensitivity: str,
            llm: Optional[Callable[[str, str], str]] = None) -> Dict[str, Any]:
    """Proposes one record for `section` from the file's text. Never saves anything.

    Returns {"record": proposed fields or None, "errors": schema errors in the proposal, "sent_to_llm": bool,
    "message": why nothing was proposed}."""
    settings = config()["intake"]
    record_schema = record_type(section)["schema"]
    allowed = PREFILL_LEVELS.get(settings["ai_prefill"])
    if allowed is None:
        raise ValueError(f"intake.ai_prefill must be one of {sorted(PREFILL_LEVELS)}")
    if sensitivity not in allowed:
        reason = "AI pre-fill is off" if not allowed else f"{sensitivity} files are not sent to the LLM (intake.ai_prefill: {settings['ai_prefill']})"
        return {"record": None, "errors": [], "sent_to_llm": False, "message": f"{reason}; fill the form manually."}
    text = extract_text(file_path)
    if not text.strip():
        return {"record": None, "errors": [], "sent_to_llm": False,
                "message": "the file has no readable text (scan or image); fill the form manually."}
    text = remove_personal_data(text)[: int(settings["max_text_chars"])]
    system = (
        "You extract one company record from a document for a bid-qualification database. Return ONLY one JSON object "
        "that matches the JSON Schema below. Copy values exactly as the document states them. Use null (or leave the "
        "field out) when the document does not state a value: never guess or invent. Dates are YYYY-MM-DD, or YYYY-MM / "
        "YYYY when the document gives no day. Do not include personal data.\n\n"
        f"Section: {section}\nJSON Schema:\n{json.dumps(record_schema, ensure_ascii=False)}"
    )
    raw = (llm or _default_llm)(system, f"<document name='{Path(file_path).name}'>\n{text}\n</document>")
    try:
        record = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {"record": None, "errors": [], "sent_to_llm": True, "message": "the AI answer was not valid JSON; fill the form manually."}
    if not isinstance(record, dict):
        return {"record": None, "errors": [], "sent_to_llm": True, "message": "the AI answer was not a record; fill the form manually."}
    record = json.loads(remove_personal_data(json.dumps(record, ensure_ascii=False)))
    return {"record": record, "errors": record_errors(section, record), "sent_to_llm": True,
            "message": "Proposed by AI from the document: check every value before saving."}
