"""Typed facts and local evaluation.

Facts come from the schema's `x-fact` annotations (types: date_validity, number, set, count).
Requirements are checked here, on this machine, against full values; only verdicts leave, through
a `View`. An LLM gets `fact_catalog()` (fact names and types, never values) and writes criteria:

    {"id": "R1", "fact": "registration:fbr_ntn", "test": "held"}
    {"id": "R2", "fact": "registration:iso_27001", "test": "valid_on", "date": "2027-03-01"}
    {"id": "R3", "facts": "financial:revenue_net:*", "aggregate": "avg", "last": 3, "op": ">=", "value": 5e8, "unit": "PKR"}
    {"id": "R4", "facts": "project:*", "aggregate": "count", "op": ">=", "value": 3,
     "where": {"capability_ids": ["data_center"], "client.type": ["bank"], "status": ["completed"],
               "min_value": {"amount": 5e7, "currency": "PKR"}, "since": "2021-01-01"}}

Verdicts are MET, NOT_MET or UNKNOWN. Missing or imprecise data gives UNKNOWN, never a wrong MET.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
import operator
from typing import Any, Dict, List, Optional

from engines.knowledge.pack import config, get_path, matches, period
from engines.knowledge.privacy import View
from engines.knowledge.records import Record, Renderer, new_item, records

OPERATORS = {">=": operator.ge, ">": operator.gt, "<=": operator.le, "<": operator.lt, "==": operator.eq}
AGGREGATES = {"avg": lambda v: sum(v) / len(v), "sum": sum, "min": min, "max": max, "latest": lambda v: v[0]}
DISCLOSURE_ORDER = ["value", "band", "verdict_only", "withheld"]
CONTRACT_TOTALS = (None, "contract_total", "framework_ceiling")


def build_facts(pack: Dict[str, Any], recs: Optional[List[Record]] = None, cfg: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    cfg = cfg or config()
    renderer = Renderer(pack, cfg)
    facts: List[Dict[str, Any]] = []
    for record in recs if recs is not None else records(pack, cfg):
        spec = record.spec.get("x-fact")
        if not spec:
            continue
        data = record.data
        family = spec["id"].replace("{" + spec["collapse"] + "}", "*") if spec.get("collapse") else None
        unit = get_path(pack, spec["unit_pointer"].strip("/").replace("/", ".")) if spec.get("unit_pointer") else spec.get("unit")

        def fact(fact_id: str, fact_family: Optional[str], **values: Any) -> Dict[str, Any]:
            item = new_item("fact", record)
            item.update(id=fact_id, type=spec["type"], family=fact_family or fact_id, **values)
            return item

        if spec["type"] == "number" and spec.get("values"):  # one fact per metric
            for metric, value in (data.get(spec["values"]) or {}).items():
                fact_id = renderer.render(spec["id"], {**data, "metric": metric})
                facts.append(fact(fact_id, family and family.replace("{metric}", metric), value=value, unit=unit))
            continue
        fact_id = renderer.render(spec["id"], data)
        if spec["type"] == "date_validity":
            held = matches(data, spec.get("held_when"))
            facts.append(fact(fact_id, family, held=held, status=data.get("status"),
                              valid_from=data.get(spec.get("valid_from", "")), valid_to=data.get(spec.get("valid_to", "")),
                              non_expiring=bool(data.get("non_expiring"))))
        elif spec["type"] == "number":
            facts.append(fact(fact_id, family, value=data.get(spec["value"]), unit=unit))
        elif spec["type"] == "set":
            facts.append(fact(fact_id, family, held=True))
        elif spec["type"] == "count":
            facts.append(fact(fact_id, family, attrs={f: get_path(data, f) for f in spec.get("filters", [])},
                              where_values=_filter_values(record.spec, spec.get("filters", []))))
        else:
            raise ValueError(f"unknown x-fact type '{spec['type']}' at {record.pointer}")
    return facts


def _filter_values(section_spec: Dict[str, Any], fields: List[str]) -> Dict[str, List[Any]]:
    """The allowed values of each enumerated filter field, from the schema (never from the data)."""
    allowed: Dict[str, List[Any]] = {}
    for field in fields:
        node: Any = section_spec.get("items") or {}
        for part in field.split("."):
            node = (node.get("properties") or {}).get(part) if isinstance(node, dict) else None
        if isinstance(node, dict) and node.get("enum"):
            allowed[field] = list(node["enum"])
    return allowed


def fact_catalog(facts: List[Dict[str, Any]], view: View) -> List[Dict[str, Any]]:
    """What an LLM may know: fact families and ids with types and units, never values. Count facts also
    list the allowed values of their `where` filters (from the schema)."""
    catalog: Dict[str, Dict[str, Any]] = {}
    for item in view.project_all(facts):
        entry = catalog.setdefault(item["family"], {"fact": item["family"], "type": item["type"], "unit": item.get("unit"), "instances": 0})
        entry["instances"] += 1
        if item.get("where_values") and not entry.get("where_values"):
            entry["where_values"] = item["where_values"]
    return sorted(catalog.values(), key=lambda e: e["fact"])


class FactRegister:
    def __init__(self, facts: List[Dict[str, Any]]) -> None:
        self.facts = facts
        self.by_id = {f["id"]: f for f in facts}

    def match(self, pattern: str) -> List[Dict[str, Any]]:
        return [f for f in self.facts if fnmatchcase(f["id"], pattern)]

    def evaluate(self, criterion: Dict[str, Any]) -> Dict[str, Any]:
        try:
            if "fact" in criterion:
                return self._check_one(criterion)
            if criterion.get("aggregate") == "count":
                return self._count(criterion)
            return self._aggregate(criterion)
        except (KeyError, TypeError, ValueError) as exc:
            return _verdict(criterion, "UNKNOWN", f"criterion not understood: {exc}", [])

    def _check_one(self, c: Dict[str, Any]) -> Dict[str, Any]:
        fact = self.by_id.get(c["fact"])
        if fact is None:
            return _verdict(c, "UNKNOWN", "not recorded in company data", [])
        held = fact.get("held", True)
        if c.get("test", "held") == "held" or fact["type"] == "set":
            return _verdict(c, "MET" if held else "NOT_MET", "held" if held else f"status: {fact.get('status')}", [fact])
        if c["test"] != "valid_on":
            raise ValueError(f"unknown test {c['test']}")
        on = period(c["date"])[0]
        if not held:
            return _verdict(c, "NOT_MET", f"status: {fact.get('status')}", [fact])
        if fact.get("valid_from") and period(fact["valid_from"])[0] > on:
            return _verdict(c, "NOT_MET", "not yet valid on that date", [fact])
        if fact.get("non_expiring"):
            return _verdict(c, "MET", "does not expire", [fact])
        if not fact.get("valid_to"):
            return _verdict(c, "UNKNOWN", "no expiry date recorded", [fact])
        earliest, latest = period(fact["valid_to"])
        if latest < on:
            return _verdict(c, "NOT_MET", "expires before that date", [fact])
        if earliest >= on:
            return _verdict(c, "MET", "valid on that date", [fact])
        return _verdict(c, "UNKNOWN", "expires around that date (exact day unknown)", [fact])

    def _aggregate(self, c: Dict[str, Any]) -> Dict[str, Any]:
        matched = self.match(c["facts"])
        if not matched:
            return _verdict(c, "UNKNOWN", "not recorded in company data", [])
        section = matched[0]["section"]
        periods = sorted({f["key"] for f in self.facts if f["section"] == section}, reverse=True)
        last = int(c.get("last", len(periods)))
        if last > len(periods):
            return _verdict(c, "UNKNOWN", f"{last} period(s) asked, {len(periods)} recorded", matched)
        wanted = periods[:last]
        by_period = {f["key"]: f for f in matched}
        used = [by_period[p] for p in wanted if p in by_period]
        missing = [p for p in wanted if by_period.get(p, {}).get("value") is None]
        if missing:
            return _verdict(c, "UNKNOWN", f"missing for {', '.join(missing)}", used)
        if c.get("unit") and any(f.get("unit") != c["unit"] for f in used):
            return _verdict(c, "UNKNOWN", "recorded in a different unit; no conversion is made", used)
        observed = AGGREGATES[c["aggregate"]]([f["value"] for f in used])
        met = OPERATORS[c["op"]](observed, c["value"])
        return _verdict(c, "MET" if met else "NOT_MET", f"{c['aggregate']} of {len(used)} value(s)", used,
                        observed=observed, unit=used[0].get("unit"))

    def _count(self, c: Dict[str, Any]) -> Dict[str, Any]:
        sure, unsure = [], []
        for fact in self.match(c["facts"]):
            outcome = _passes(fact.get("attrs") or {}, c.get("where") or {})
            if outcome is True:
                sure.append(fact)
            elif outcome is None:
                unsure.append(fact)
        compare = OPERATORS[c["op"]]
        if compare(len(sure), c["value"]):
            verdict = "MET"
        elif c["op"] in (">=", ">") and compare(len(sure) + len(unsure), c["value"]):
            verdict = "UNKNOWN"
        else:
            verdict = "NOT_MET"
        reason = f"{len(sure)} matching" + (f", {len(unsure)} more with incomplete data" if unsure else "")
        return _verdict(c, verdict, reason, sure + unsure, observed=len(sure), unit="count")


def _passes(attrs: Dict[str, Any], where: Dict[str, Any]) -> Optional[bool]:
    """True, False, or None when the data is too incomplete to decide."""
    unsure = False
    for key, wanted in where.items():
        if key == "min_value":
            value = attrs.get("contract_value") or {}
            if not value.get("value_known") or value.get("currency") != wanted["currency"] or value.get("basis") not in CONTRACT_TOTALS:
                unsure = True
            elif value["amount"] < wanted["amount"]:
                return False
        elif key == "since":
            when = attrs.get("end_date") or attrs.get("award_date")
            if not when:
                unsure = True
            elif period(when)[1] < period(wanted)[0]:
                return False
            elif period(when)[0] < period(wanted)[0]:
                unsure = True
        else:
            value = attrs.get(key)
            values = value if isinstance(value, list) else [value]
            if not set(values) & set(wanted if isinstance(wanted, list) else [wanted]):
                return False
    return None if unsure else True


def _verdict(criterion: Dict[str, Any], verdict: str, reason: str, used: List[Dict[str, Any]], **extra: Any) -> Dict[str, Any]:
    """A verdict is at most internal (aggregation anonymizes); its disclosure is the strictest of its non-public facts'."""
    private = [f for f in used if f["level"] != "public"]
    disclosure = {profile: max(((f.get("disclosure") or {}).get(profile, "withheld") for f in private), key=DISCLOSURE_ORDER.index)
                  for profile in {p for f in private for p in (f.get("disclosure") or {})}}
    evidence = list(dict.fromkeys(e for f in used for e in f.get("evidence_ids", [])))
    return {"id": criterion.get("id"), "kind": "verdict", "criterion": criterion, "verdict": verdict, "reason": reason,
            "facts": [f["id"] for f in used], "evidence_ids": evidence,
            "level": "internal" if private else "public", "disclosure": disclosure, "observed": None, **extra}
