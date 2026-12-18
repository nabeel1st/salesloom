"""Privacy: everything leaves the engine through `View(pack, profile).project(item)`.

Per profile an item is shown in full, redacted (the record's disclosure mode), reduced to a band or
a bare verdict (`x-disclosure`), abstracted (restricted records) or withheld. A last scrub replaces
personal-data patterns and identifying strings of restricted records, wherever they appear.
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, Iterator, List, Optional, Tuple

from engines.knowledge.pack import config, get_path
from engines.knowledge.records import Record, band, records

_SAFE_KEYS = ("id", "kind", "type", "section", "key", "pointer", "level", "family", "index")


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)
    elif isinstance(node, str):
        yield node


class View:
    """What one consumer profile (config `privacy.profiles`) may see of a pack."""

    def __init__(self, pack: Dict[str, Any], profile: str, cfg: Optional[Dict[str, Any]] = None,
                 recs: Optional[List[Record]] = None) -> None:
        cfg = cfg or config()
        self.privacy = cfg["privacy"]
        if profile not in self.privacy["profiles"]:
            raise ValueError(f"unknown profile '{profile}'")
        self.name = profile
        self.rules = self.privacy["profiles"][profile]
        self.bands = self.privacy.get("bands") or {}
        self.pii = [re.compile(p) for p in self.privacy["pii_patterns"].values()]
        recs = recs if recs is not None else records(pack, cfg)
        terms = {text for r in recs if r.level == "restricted" for field in self.privacy.get("identifying_fields", [])
                 for text in _strings(get_path(r.data, field)) if len(text.strip()) >= 6}
        self.restricted_terms = re.compile("|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)), re.I) if terms else None
        self.visible_evidence = {r.key for r in recs if r.section == "evidence" and self.sees(r)}

    def visibility(self, level: str, mode: Optional[str] = None) -> Tuple[Optional[str], List[str]]:
        """(form, fields to drop): form is "full", "abstract" or None (not shown in full or abstract)."""
        if level == "restricted" and level not in self.rules["allow"]:
            return ("abstract" if self.rules.get("restricted") == "abstract" else None), []
        if level not in self.rules["allow"]:
            return None, []
        if not self.rules.get("record_disclosure") or not mode:
            return "full", []
        rule = (self.privacy.get("disclosure_modes") or {}).get(mode)
        if rule is None or rule.get("withhold"):
            return None, []  # an unknown mode fails closed
        return ("abstract" if rule.get("abstract") else "full"), list(rule.get("drop") or [])

    def sees(self, record: Record) -> bool:
        """True when this profile sees the record in full (possibly with fields dropped)."""
        disclosure = record.data.get("disclosure")
        return self.visibility(record.level, disclosure.get("mode") if isinstance(disclosure, dict) else None)[0] == "full"

    def project(self, item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        form, drop = self.visibility(item["level"], item.get("mode"))
        if form is None:
            outside = item["level"] not in self.rules["allow"] and item["level"] != "restricted"
            return self._reduced(item) if outside else None
        if form == "abstract":
            shown = {k: item[k] for k in _SAFE_KEYS if k in item}
            shown["abstract"] = item.get("abstract") or "restricted record"
            if item["kind"] == "card":
                shown.update(title=f"Restricted {item['section']} record", fields={}, text=shown["abstract"])
            return self._scrub(shown)
        shown = copy.deepcopy(item)
        for name in drop:
            for container in ("fields", "attrs"):
                (shown.get(container) or {}).pop(name, None)
        shown["evidence_ids"] = [e for e in shown.get("evidence_ids", []) if e in self.visible_evidence]
        shown.pop("abstract", None)
        if shown["kind"] == "card":
            shown["text"] = "\n".join([shown["title"]] + [f"{k.split('.')[-1]}: {v}" for k, v in shown["fields"].items()])
        return self._scrub(shown)

    def project_all(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [shown for shown in (self.project(i) for i in items) if shown is not None]

    def _reduced(self, item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Outside the profile's levels: only what x-disclosure allows (a band, or the bare verdict)."""
        mode = (item.get("disclosure") or {}).get(self.name)
        if item["kind"] == "card" or mode not in ("band", "verdict_only"):
            return None
        shown = {k: item[k] for k in _SAFE_KEYS + ("criterion", "verdict", "unit") if k in item}
        if mode == "band" and item.get("value") is not None:
            shown["value_band"] = band(item["value"], item.get("unit"), self.bands)
        if mode == "band" and item.get("observed") is not None:
            shown["observed_band"] = band(item["observed"], item.get("unit"), self.bands)
        return self._scrub(shown)

    def scrub_text(self, text: str) -> str:
        for rx in self.pii:
            text = rx.sub("[redacted]", text)
        return self.restricted_terms.sub("[restricted]", text) if self.restricted_terms else text

    def _scrub(self, node: Any) -> Any:
        if isinstance(node, dict):
            return {k: self._scrub(v) for k, v in node.items()}
        if isinstance(node, list):
            return [self._scrub(v) for v in node]
        return self.scrub_text(node) if isinstance(node, str) else node
