"""Records and cards: the pack walked once with its schema.

A record is a list item or object whose schema declares `x-key`, `x-card` or `x-fact`. Its level
comes from `x-sensitivity` (inherited downwards); a list's `x-sensitivity-field` can raise an item's
level, never lower it. `x-active-when` skips records that are not in force (e.g. unconfirmed policy);
archived records (`archived: true`) are always skipped.
Cards are rendered from `x-card` templates: only the listed fields enter a card.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Dict, List, Optional

from engines.knowledge.pack import config, get_path, is_archived, load_schema, matches, period

EVIDENCE_FIELDS = ("evidence_ids", "completion_evidence_ids", "source_evidence_ids", "cv_evidence_id", "superseded_by")
_PLACEHOLDER = re.compile(r"\{([\w.]+)(?:\|(\w+))?\}")


@dataclass(frozen=True)
class Record:
    section: str                # e.g. "projects", "financials.years", "company"
    key: str                    # stable key from x-key (the section name for single objects)
    pointer: str                # JSON pointer into the pack: the citation
    data: Dict[str, Any]
    spec: Dict[str, Any]        # the schema node carrying the x- annotations
    level: str
    abstract: Optional[str]     # set for restricted records: their only shareable form
    disclosure: Dict[str, str]  # x-disclosure per profile, inherited like x-sensitivity


# ------------------------------------------------------------------ values & templates

def _short(n: float) -> str:
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= size:
            return f"{n / size:g}{suffix}"
    return f"{n:g}"


def band(amount: Optional[float], unit: Optional[str], bands: Dict[str, List[float]]) -> str:
    """`PKR 50M-100M` style range for an amount; `undisclosed` when unknown or unbanded."""
    bounds = bands.get(unit or "")
    if amount is None or not bounds:
        return "undisclosed"
    prefix = "" if unit == "count" else f"{unit} "
    if amount < bounds[0]:
        return f"{prefix}< {_short(bounds[0])}"
    for low, high in zip(bounds, bounds[1:]):
        if amount < high:
            return f"{prefix}{_short(low)}-{_short(high)}"
    return f"{prefix}>= {_short(bounds[-1])}"


def as_text(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"
    if isinstance(value, list):
        return ", ".join(as_text(v) for v in value if v not in (None, ""))
    if isinstance(value, dict):
        return "; ".join(f"{k}: {as_text(v)}" for k, v in value.items() if v not in (None, "", []))
    return "" if value is None else str(value)


class Renderer:
    """Fills `{field}` placeholders, with filters: {field|year}, {field|labels}, {field|band}, {field|slug}."""

    def __init__(self, pack: Dict[str, Any], cfg: Dict[str, Any]) -> None:
        self.labels = {t["id"]: t["label"] for t in pack["capabilities"]["taxonomy"]}
        self.bands = cfg["privacy"].get("bands") or {}

    def value(self, data: Any, field: str, flt: Optional[str] = None) -> str:
        raw = get_path(data, field)
        if flt == "year":
            return str(period(raw)[0].year) if raw else "year unknown"
        if flt == "labels":
            return ", ".join(self.labels.get(v, v) for v in raw or [])
        if flt == "band":
            raw = raw or {}
            return band(raw.get("amount") if raw.get("value_known", True) else None, raw.get("currency"), self.bands)
        if flt == "slug":
            return re.sub(r"[^a-z0-9]+", "_", str(raw or "").lower()).strip("_")
        return as_text(raw)

    def render(self, template: str, data: Any) -> str:
        return _PLACEHOLDER.sub(lambda m: self.value(data, m.group(1), m.group(2)), template)


# ------------------------------------------------------------------ records

def records(pack: Dict[str, Any], cfg: Optional[Dict[str, Any]] = None) -> List[Record]:
    cfg = cfg or config()
    levels = cfg["privacy"]["levels"]
    renderer = Renderer(pack, cfg)
    found: List[Record] = []

    def raise_level(level: str, other: Any) -> str:
        return other if other in levels and levels.index(other) > levels.index(level) else level

    def is_record(spec: Dict[str, Any]) -> bool:
        return any(k in spec for k in ("x-card", "x-fact", "x-key"))

    def add(section: str, key: str, ptr: str, data: Dict[str, Any], spec: Dict[str, Any], level: str, disclosure: Dict[str, str]) -> None:
        abstract = None
        if level == "restricted":
            template = spec.get("x-restricted-abstract")
            abstract = renderer.render(template, data) if template else "restricted record"
        found.append(Record(section, key, ptr, data, spec, level, abstract, disclosure))

    def walk(schema: Dict[str, Any], data: Any, ptr: str, level: str, section: str, disclosure: Dict[str, str]) -> None:
        level = schema.get("x-sensitivity", level)
        disclosure = schema.get("x-disclosure", disclosure)
        if isinstance(data, dict):
            if is_record(schema):
                if not matches(data, schema.get("x-active-when")):
                    return
                add(section, section, ptr, data, schema, level, disclosure)
            for key, sub in (schema.get("properties") or {}).items():
                if key in data:
                    walk(sub, data[key], f"{ptr}/{key}", level, f"{section}.{key}" if section else key, disclosure)
        elif isinstance(data, list) and isinstance(schema.get("items"), dict):
            for idx, item in enumerate(data):
                item_level = level
                if isinstance(item, dict):
                    if is_archived(item) or not matches(item, schema.get("x-active-when")):
                        continue
                    item_level = raise_level(level, item.get(schema.get("x-sensitivity-field", "")))
                    if is_record(schema):
                        add(section, str(item.get(schema.get("x-key", ""), idx)), f"{ptr}/{idx}", item, schema, item_level, disclosure)
                walk(schema["items"], item, f"{ptr}/{idx}", item_level, section, disclosure)

    walk(load_schema(pack["meta"]["schema_version"]), pack, "", cfg["privacy"].get("default_level", "internal"), "", {})
    return found


def evidence_ids_of(data: Dict[str, Any]) -> List[str]:
    """Evidence ids a record cites directly (its own fields and one level of nested objects)."""
    found: List[str] = []
    for scope in [data] + [v for v in data.values() if isinstance(v, dict)]:
        for field in EVIDENCE_FIELDS:
            value = scope.get(field)
            found += value if isinstance(value, list) else ([value] if isinstance(value, str) else [])
    return list(dict.fromkeys(found))


def new_item(kind: str, record: Record) -> Dict[str, Any]:
    """The envelope shared by cards and facts; privacy decisions read these keys."""
    disclosure = record.data.get("disclosure")
    return {
        "id": None, "kind": kind, "section": record.section, "key": record.key, "pointer": record.pointer,
        "level": record.level, "abstract": record.abstract,
        "mode": disclosure.get("mode") if isinstance(disclosure, dict) else None,
        "disclosure": record.disclosure,
        "evidence_ids": [record.key] if record.section == "evidence" else evidence_ids_of(record.data),
    }


def build_cards(pack: Dict[str, Any], recs: Optional[List[Record]] = None, cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """One card per record with an `x-card` template. Card ids are `<section>:<key>` (stable across rebuilds)."""
    cfg = cfg or config()
    renderer = Renderer(pack, cfg)
    cards = []
    for record in recs if recs is not None else records(pack, cfg):
        template = record.spec.get("x-card")
        if not template:
            continue
        fields = {}
        for entry in template["body"]:
            name, _, flt = entry.partition("|")
            if get_path(record.data, name) not in (None, "", [], {}):
                fields[name] = renderer.value(record.data, name, flt or None)
        card = new_item("card", record)
        card.update(id=f"{record.section}:{record.key}", title=renderer.render(template["title"], record.data),
                    fields=fields, index=template.get("index", True))
        cards.append(card)
    return cards
