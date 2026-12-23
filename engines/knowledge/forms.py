"""Company Knowledge forms: what the admin sees, and what the system does so they never have to.

`form_spec` turns a category's JSON Schema plus config `library.form` into a clean form: plain labels, one help line,
sections, the right input per field (date, amount, yes/no, choice with words, picked-by-name links, rows for lists),
and nothing the system owns (ids, codes, document ids, privacy flags). Privacy is one question ("Can this appear in
proposals?") that `complete` maps to the detailed fields. `complete` also assigns ids and codes and fills defaults, so
a saved record is always whole. `readable_errors` turns schema errors into "Client is required"-style messages.
"""

from __future__ import annotations

import copy
import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from engines.knowledge import pack as kp
from engines.knowledge.pack import ARCHIVED, PackError, get_pointer, is_archived

DATE_PATTERN = "^[0-9]{4}"  # partial dates: YYYY, YYYY-MM or YYYY-MM-DD
SHARING = "sharing"


class FormError(PackError):
    """A record the admin filled in that cannot be saved; `fields` maps a field path to a plain message."""

    def __init__(self, errors: List[str], fields: Dict[str, str]) -> None:
        super().__init__(errors)
        self.fields = fields


def _form_cfg() -> Dict[str, Any]:
    return kp.config()["library"].get("form") or {}


def _cat_cfg(category_id: str) -> Dict[str, Any]:
    return (_form_cfg().get("categories") or {}).get(category_id) or {}


def words(value: str) -> str:
    """"sector_regulator" -> "Sector regulator"."""
    text = str(value).replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _types(node: Dict[str, Any]) -> List[str]:
    t = node.get("type")
    return t if isinstance(t, list) else [t] if t else []


def _field_cfg(category_id: str, path: str) -> Dict[str, Any]:
    """Label / help for a field: the category's entry for the full path, else the shared entry for its last name."""
    shared = (_form_cfg().get("fields") or {}).get(path.split(".")[-1]) or {}
    return {**shared, **((_cat_cfg(category_id).get("fields") or {}).get(path) or {})}


def _options(name: str, values: Iterable[Any]) -> List[Dict[str, Any]]:
    labels = (_form_cfg().get("options") or {}).get(name) or {}
    return [{"value": v, "label": labels.get(v) or words(v)} for v in values if v is not None]


def _is_system(name: str, category_id: str) -> bool:
    return name in set(_form_cfg().get("system_fields") or []) or name in (_cat_cfg(category_id).get("auto") or {})


# ------------------------------------------------------------------ the form the admin sees

def _link_options(link: Dict[str, Any], view: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The records a link field picks from, by name: [{value: id, label: name}] (config library.form.links)."""
    from engines.knowledge import library

    items = get_pointer(view, "/" + link["section"].replace(".", "/")) or []
    renderer = library.Renderer(view, kp.config())
    key = link["key"]
    return sorted(({"value": it[key], "label": renderer.render(link.get("label") or "{" + key + "}", it).strip(" ()") or it[key]}
                   for it in items if isinstance(it, dict) and it.get(key) and not is_archived(it)),
                  key=lambda o: o["label"].lower())


def _field(category_id: str, path: str, node: Dict[str, Any], required: bool, view: Dict[str, Any]) -> Dict[str, Any]:
    cfg, name = _field_cfg(category_id, path), path.split(".")[-1]
    types = _types(node)
    spec: Dict[str, Any] = {"path": path, "label": cfg.get("label") or words(name), "required": required}
    if cfg.get("help"):
        spec["help"] = cfg["help"]
    links = _form_cfg().get("links") or {}
    if name in links and "array" in types:
        return {**spec, "kind": "links", "options": _link_options(links[name], view)}
    if "enum" in node:
        return {**spec, "kind": "choice", "options": _options(name, node["enum"])}
    if "boolean" in types:
        return {**spec, "kind": "switch"}
    if "number" in types or "integer" in types:
        return {**spec, "kind": "number", "integer": "integer" in types}
    if "array" in types:
        items = node.get("items") or {}
        if items.get("properties"):
            req = set(items.get("required") or [])
            row_fields = [_field(category_id, f"{path}.{k}", v, k in req, view)
                          for k, v in items["properties"].items() if not _is_system(k, category_id)]
            return {**spec, "kind": "rows", "item": cfg.get("item") or "item", "fields": row_fields}
        return {**spec, "kind": "tags", **({"options": _options(name, items["enum"])} if items.get("enum") else {})}
    if "object" in types and node.get("properties"):  # e.g. paid-up capital: amount + currency
        req = set(node.get("required") or [])
        return {**spec, "kind": "group", "nullable": "null" in types,
                "fields": [_field(category_id, f"{path}.{k}", v, k in req, view) for k, v in node["properties"].items()
                           if not _is_system(k, category_id)]}
    if name == "currency":
        return {**spec, "kind": "currency", "options": _form_cfg().get("currencies") or []}
    if str(node.get("pattern") or "").startswith(DATE_PATTERN) and "-" in str(node.get("pattern")):
        return {**spec, "kind": "date"}
    long = name in set(_form_cfg().get("long_text") or [])
    if node.get("minLength", 0) > 1:  # the form checks it before saving; a real minimum is also said up front
        spec["min_length"] = int(node["minLength"])
        if spec["min_length"] >= 10:
            spec["help"] = f"{spec.get('help', '')} At least {spec['min_length']} characters.".strip()
    return {**spec, "kind": "longtext" if long else "text"}


def _leaves(schema: Dict[str, Any], category_id: str, prefix: str = "", required: bool = True) -> Dict[str, Tuple[Dict, bool]]:
    """Every visible field by path, objects opened up ("client.name"); lists and amount groups stay one field."""
    out: Dict[str, Tuple[Dict, bool]] = {}
    req = set(schema.get("required") or [])
    for name, node in (schema.get("properties") or {}).items():
        if _is_system(name, category_id):
            continue
        path = f"{prefix}{name}"
        types = _types(node)
        if "object" in types and node.get("properties") and "null" not in types:
            out.update(_leaves(node, category_id, f"{path}.", required and name in req))
        else:
            out[path] = (node, required and name in req)
    return out


def form_spec(category_id: str, schema: Dict[str, Any], view: Dict[str, Any]) -> Dict[str, Any]:
    """{intro, prefill, sections: [{title, fields: [field spec]}], sharing?}: what the record panel renders."""
    cfg = _cat_cfg(category_id)
    leaves = _leaves(schema, category_id)
    used: set = set()
    sections = []
    for section in cfg.get("sections") or []:
        fields = []
        for path in section.get("fields") or []:
            if path == SHARING:
                fields.append(sharing_spec())
                continue
            matched = [p for p in leaves if p == path or p.startswith(path + ".")]
            for p in matched:
                fields.append(_field(category_id, p, *leaves[p], view))
                used.add(p)
        if fields:
            sections.append({"title": section.get("title") or "", "fields": fields})
    rest = [_field(category_id, p, *leaves[p], view) for p in leaves if p not in used]
    if rest:
        sections.append({"title": "More details", "collapsed": True, "fields": rest})
    show_if = cfg.get("show_if") or {}
    for section in sections:
        for field in section["fields"]:
            if field["path"] in show_if:
                field["show_if"] = show_if[field["path"]]
    from engines.knowledge import library

    restricted = bool(library.category(category_id).get("restricted"))
    return {"intro": cfg.get("intro") or "", "sections": sections,
            "prefill": bool(cfg.get("prefill")) and not restricted and kp.config()["intake"].get("ai_prefill") != "off"}


def sharing_spec() -> Dict[str, Any]:
    cfg = _form_cfg().get("sharing") or {}
    return {"path": SHARING, "kind": "sharing", "label": cfg.get("label") or "Can this appear in proposals?",
            "required": True, "options": [{k: o[k] for k in ("value", "label", "help", "match", "set") if k in o}
                                          for o in cfg.get("options") or []]}


def blank(category_id: str) -> Dict[str, Any]:
    """A new record's starting values (the category's defaults)."""
    return copy.deepcopy(_cat_cfg(category_id).get("defaults") or {})


# ------------------------------------------------------------------ what the system fills in

def _deep_defaults(record: Dict[str, Any], defaults: Dict[str, Any]) -> Dict[str, Any]:
    for key, value in defaults.items():
        if key not in record or record[key] is None and value is not None:
            record[key] = copy.deepcopy(value)
        elif isinstance(value, dict) and isinstance(record.get(key), dict):
            _deep_defaults(record[key], value)
    return record


def slug(text: str, taken: Iterable[str] = (), limit: int = 60) -> str:
    """A code from words (whole words, up to `limit` characters), unique among `taken`:
    "Federal Board of Revenue (FBR) tax" -> "federal_board_of_revenue_fbr_tax"."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    parts: List[str] = []
    for word in re.findall(r"[a-z0-9]+", ascii_text.lower()):
        if parts and len("_".join(parts + [word])) > limit:
            break
        parts.append(word[:limit])
    base = "_".join(parts) or "item"
    taken = set(taken)
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}_{n}", n + 1
    return candidate


def _existing(category_id: str, view: Dict[str, Any], key: str, skip: Optional[int]) -> List[str]:
    from engines.knowledge import library

    items = get_pointer(view, library._pointer(library.category(category_id))) or []
    return [str(it.get(key)) for i, it in enumerate(items) if isinstance(it, dict) and it.get(key) and i != skip]


def complete(category_id: str, record: Dict[str, Any], view: Dict[str, Any], *, index: Optional[int],
             previous: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The record ready to save: defaults filled, ids and codes assigned (new records, or where missing), "status as of"
    stamped when the status changes, and the privacy fields consistent. The admin's values are kept."""
    cfg = _cat_cfg(category_id)
    record = {k: v for k, v in copy.deepcopy(record).items() if k != SHARING}
    if index is None or previous is None:
        record = _deep_defaults(record, cfg.get("defaults") or {})
    for key, rule in (cfg.get("auto") or {}).items():
        taken = _existing(category_id, view, key, index)
        if record.get(key) and record[key] not in taken and (previous or {}).get(key) == record[key]:
            continue  # an existing record keeps its id
        kind, _, arg = str(rule).partition(":")
        if kind == "next":
            prefix = arg.split("{")[0]
            numbers = [int(m.group(1)) for t in taken if (m := re.match(re.escape(prefix) + r"(\d+)$", t))]
            record[key] = arg.format(max(numbers, default=0) + 1)
        elif kind == "slug":
            source = " ".join(str(record.get(f) or "") for f in arg.split(","))
            record[key] = slug(source, taken)
    props = _schema_props(category_id)
    if "status_as_of" in props and (previous is None or previous.get("status") != record.get("status")):
        record["status_as_of"] = date.today().isoformat()
    if "sensitivity" in record and "restriction_reason" in props:  # only records that have a restriction reason
        if (previous or {}).get("sensitivity") == "restricted" and (record.get("disclosure") or {}).get("mode") != "full":
            record["sensitivity"], record["restriction_reason"] = "restricted", previous.get("restriction_reason")
        elif record.get("sensitivity") != "restricted":
            record["restriction_reason"] = None
    return record


def _schema_props(category_id: str) -> Dict[str, Any]:
    from engines.knowledge import library

    return library._schema_at(library.category(category_id)["section"]).get("properties") or {}


# ------------------------------------------------------------------ errors in words

def readable_errors(category_id: str, errors: List[str], pointer: str) -> Dict[str, str]:
    """Schema errors of one record ("/projects/44/client/name: 'name' is a required property") as plain messages by
    field path ({"client.name": "Client is required"})."""
    fields: Dict[str, str] = {}
    for error in errors:
        where, _, message = error.partition(": ")
        if not (where == pointer or where.startswith(pointer + "/")):
            continue
        parts = [p for p in where[len(pointer):].strip("/").split("/") if p and not p.isdigit()]
        missing = re.match(r"'([^']+)' is a required property", message)
        if missing:
            parts.append(missing.group(1))
        path = ".".join(parts)
        if not path or _is_system(parts[-1], category_id):
            continue
        label = _field_cfg(category_id, path).get("label") or words(parts[-1])
        if missing:
            text = f"{label} is required."
        elif "does not match" in message and "[0-9]{4}" in message:
            text = f"{label}: enter a date (a year, month and year, or full date)."
        elif "is not one of" in message:
            text = f"{label}: choose one of the options."
        elif "is not of type" in message:
            text = f"{label}: {'enter a number' if 'number' in message or 'integer' in message else 'check this value'}."
        elif "is too short" in message:
            text = f"{label}: add a little more detail."
        elif "is too long" in message:
            text = f"{label}: shorten it."
        elif "does not match" in message:
            text = f"{label}: check the format."
        else:
            text = f"{label}: {message}"
        fields.setdefault(path, text)
    return fields


# ------------------------------------------------------------------ start from a document

def strip_system(category_id: str, record: Any) -> Any:
    """The AI's answer without anything the system owns (ids, document links, privacy flags), at any depth."""
    if isinstance(record, dict):
        return {k: strip_system(category_id, v) for k, v in record.items() if not _is_system(k, category_id)}
    if isinstance(record, list):
        return [strip_system(category_id, v) for v in record]
    return record


def prefill(category_id: str, file_path: Path, *, llm=None) -> Dict[str, Any]:
    """Reads a document (certificate, CV, completion letter) and proposes the form's values. Nothing is saved. The
    category decides what may be read (restricted categories never go to the AI); config intake.ai_prefill applies."""
    from engines.knowledge import library
    from engines.knowledge.intake import prefill as read_document

    cat = library.category(category_id)
    if cat.get("restricted") or not _cat_cfg(category_id).get("prefill"):
        return {"record": None, "sent_to_llm": False, "message": "This kind of record is filled in by hand."}
    result = read_document(cat["section"], Path(file_path), sensitivity="internal", llm=llm)
    record = strip_system(category_id, result.get("record")) if result.get("record") else None
    if record is not None:
        record = {k: v for k, v in record.items() if v not in (None, "", [], {})}
    message = result.get("message") or ""
    return {"record": record, "sent_to_llm": bool(result.get("sent_to_llm")),
            "message": "Filled in from the document: check each value before saving." if record else message[:1].upper() + message[1:]}
