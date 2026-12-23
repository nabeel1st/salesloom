"""The company data pack: configuration, partial dates, load / validate / save, audit log, health report."""

from __future__ import annotations

import calendar
import copy
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil
from typing import Any, Callable, Dict, Iterator, List, Optional

import jsonschema

from server.shared.io import atomic_write_json, file_stamp, load_yaml_safe

ENGINE_DIR = Path(__file__).resolve().parent
REPO_ROOT = ENGINE_DIR.parents[1]


class PackError(ValueError):
    """The pack cannot be used. `errors` lists every problem with its JSON pointer."""

    def __init__(self, errors: List[str]) -> None:
        super().__init__(f"Company data pack is invalid ({len(errors)} error(s)): " + "; ".join(errors[:5]))
        self.errors = errors


# ------------------------------------------------------------------ config

def config() -> Dict[str, Any]:
    return load_yaml_safe(ENGINE_DIR / "config.yaml")


def path(key: str) -> Path:
    return (REPO_ROOT / config()["paths"][key]).resolve()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ partial dates

def period(value: str) -> tuple[date, date]:
    """The (earliest, latest) day a partial date can mean: `2027-02` -> (2027-02-01, 2027-02-28)."""
    parts = [int(p) for p in str(value).split("-")]
    if len(parts) == 1:
        return date(parts[0], 1, 1), date(parts[0], 12, 31)
    year, month = parts[0], parts[1]
    if len(parts) == 2:
        return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    day = date(year, month, parts[2])
    return day, day


def fiscal_year_end(fiscal_year: str, month_day: str) -> date:
    """`FY2025` + `06-30` -> 2025-06-30 (a fiscal year is named after the year it ends in)."""
    month, day = (int(p) for p in month_day.split("-"))
    return date(int(fiscal_year[2:]), month, day)


def months_between(earlier: date, later: date) -> int:
    return (later.year - earlier.year) * 12 + (later.month - earlier.month) - (later.day < earlier.day)


# ------------------------------------------------------------------ helpers

def get_path(data: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        data = data.get(part) if isinstance(data, dict) else None
    return data


def get_pointer(doc: Any, pointer: str) -> Any:
    for part in [p for p in pointer.split("/") if p]:
        doc = doc.get(part) if isinstance(doc, dict) else (doc[int(part)] if isinstance(doc, list) and part.isdigit() and int(part) < len(doc) else None)
    return doc


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def iter_strings(node: Any, pointer: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield from iter_strings(value, f"{pointer}/{key}")
    elif isinstance(node, list):
        for idx, value in enumerate(node):
            yield from iter_strings(value, f"{pointer}/{idx}")
    elif isinstance(node, str):
        yield pointer, node


def _duplicates(values: List[str], label: str) -> List[str]:
    seen: set[str] = set()
    found = []
    for value in values:
        if value in seen:
            found.append(f"duplicate {label}: {value}")
        seen.add(value)
    return found


# ------------------------------------------------------------------ load, validate, save

ARCHIVED = "archived"  # on any list record: kept in the pack for history, left out of company knowledge and health checks


def is_archived(item: Any) -> bool:
    return isinstance(item, dict) and item.get(ARCHIVED) is True


def _allow_archive(node: Any, defs: Dict[str, Any]) -> None:
    """Lets every record of every list carry `archived: true` (records are archived, never deleted)."""
    if isinstance(node, dict):
        items = node.get("items")
        if node.get("type") == "array" and isinstance(items, dict):
            target = defs[items["$ref"].split("/")[-1]] if "$ref" in items else items
            if target.get("type") == "object" and isinstance(target.get("properties"), dict):
                target["properties"].setdefault(ARCHIVED, {
                    "type": "boolean", "description": "Archived: kept for history, left out of company knowledge."})
        for value in node.values():
            _allow_archive(value, defs)
    elif isinstance(node, list):
        for value in node:
            _allow_archive(value, defs)


def load_schema(schema_version: str) -> Dict[str, Any]:
    """The registered schema for `meta.schema_version` ("1.0" -> company_pack.v1.schema.json), with `archived`
    allowed on every list record."""
    major = str(schema_version).split(".")[0]
    schema_file = ENGINE_DIR / f"company_pack.v{major}.schema.json"
    if not major.isdigit() or not schema_file.is_file():
        registered = sorted(p.name for p in ENGINE_DIR.glob("company_pack.v*.schema.json"))
        raise PackError([f"/meta/schema_version: '{schema_version}' is not a registered schema ({registered})"])
    schema = json.loads(schema_file.read_text(encoding="utf-8"))
    _allow_archive(schema, schema.get("$defs", {}))
    return schema


def validate_pack(pack: Dict[str, Any]) -> List[str]:
    """Schema, cross-reference and personal-data errors. An empty list means the pack is usable."""
    if not isinstance(pack, dict) or not isinstance(pack.get("meta"), dict):
        return ["/meta: missing"]
    try:
        schema = load_schema(pack["meta"].get("schema_version", ""))
    except PackError as exc:
        return exc.errors
    errors = [f"/{'/'.join(map(str, e.absolute_path))}: {e.message}"
              for e in jsonschema.Draft202012Validator(schema).iter_errors(pack)]
    if errors:
        return errors  # the cross-checks below assume a valid structure

    evidence_ids = {e["evidence_id"] for e in pack["evidence"]}
    capability_ids = {t["id"] for t in pack["capabilities"]["taxonomy"]}
    domain_ids = {d["id"] for d in pack["capabilities"]["domains"]}
    errors += _duplicates([p["project_id"] for p in pack["projects"]], "project_id")
    errors += _duplicates([e["evidence_id"] for e in pack["evidence"]], "evidence_id")
    errors += _duplicates([r["code"] for r in pack["registrations"]], "registration code")
    errors += _duplicates([t["id"] for t in pack["capabilities"]["taxonomy"]], "capability id")

    pii = {name: re.compile(pattern) for name, pattern in config()["privacy"]["pii_patterns"].items()}
    for pointer, value in iter_strings(pack):
        if re.search(r"/(evidence_ids|completion_evidence_ids|source_evidence_ids)/\d+$|/(cv_evidence_id|superseded_by)$", pointer) and value not in evidence_ids:
            errors.append(f"{pointer}: unknown evidence id {value}")
        if re.search(r"/capability_ids/\d+$", pointer) and value not in capability_ids:
            errors.append(f"{pointer}: capability id not in taxonomy: {value}")
        errors += [f"{pointer}: looks like personal data ({name})" for name, rx in pii.items() if rx.search(value)]

    for idx, item in enumerate(pack["capabilities"]["taxonomy"]):
        if item["domain_id"] not in domain_ids:
            errors.append(f"/capabilities/taxonomy/{idx}/domain_id: unknown domain {item['domain_id']}")
    for idx, project in enumerate(pack["projects"]):
        where = f"/projects/{idx}"
        if project["sensitivity"] == "restricted" and not project.get("restriction_reason"):
            errors.append(f"{where}: restricted project needs restriction_reason")
        value = project["contract_value"]
        if value["value_known"] and (value.get("amount") is None or not value.get("currency")):
            errors.append(f"{where}/contract_value: value_known=true needs amount and currency")
        if project.get("start_date") and project.get("end_date") and period(project["end_date"])[1] < period(project["start_date"])[0]:
            errors.append(f"{where}: end_date is before start_date")
    return errors


_PACK_CACHE: Dict[str, tuple] = {}  # validated pack per file, reused while the file is unchanged


def load_pack(pack_file: Optional[Path] = None) -> Dict[str, Any]:
    """Loads and validates the pack; raises PackError listing every problem. Validated once per version of the file
    (the library pages read it on every request); each caller gets its own copy."""
    pack_file = Path(pack_file) if pack_file else path("pack_file")
    if not pack_file.is_file():
        raise PackError([f"pack file not found: {pack_file}"])
    key, stamp = str(pack_file.resolve()), file_stamp(pack_file)
    cached = _PACK_CACHE.get(key)
    if cached is None or cached[0] != stamp:
        try:
            pack = json.loads(pack_file.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise PackError([f"not valid JSON: {exc}"]) from exc
        errors = validate_pack(pack)
        if errors:
            raise PackError(errors)
        cached = _PACK_CACHE[key] = (stamp, pack)
    return copy.deepcopy(cached[1])


def save_pack(pack: Dict[str, Any], *, actor: str, reason: str, pack_file: Optional[Path] = None) -> int:
    """Validates and writes a new pack version: version bumped, previous version backed up, audited."""
    pack_file = Path(pack_file) if pack_file else path("pack_file")
    previous = json.loads(pack_file.read_text(encoding="utf-8-sig")) if pack_file.is_file() else None
    version = max(int(pack["meta"].get("pack_version", 0)), int((previous or {}).get("meta", {}).get("pack_version", 0))) + 1
    pack = {**pack, "meta": {**pack["meta"], "pack_version": version, "prepared_at": now_iso(), "prepared_by": actor}}
    errors = validate_pack(pack)
    if errors:
        raise PackError(errors)
    if previous is not None:  # every replaced version is kept next to the pack, in versions/
        backups = pack_file.parent / "versions"
        backups.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pack_file, backups / f"company_pack.v{previous['meta'].get('pack_version', 0)}.json")
    atomic_write_json(pack_file, pack)
    audit("pack.saved", actor, pack_version=version, reason=reason)
    return version


def audit(event: str, actor: str, **details: Any) -> None:
    """Appends one JSON line to the audit log."""
    log = path("audit_log")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": now_iso(), "event": event, "actor": actor, **details}, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------ health

class HealthContext:
    def __init__(self, pack: Dict[str, Any], today: date, evidence_dir: Path) -> None:
        self.pack, self.today, self.evidence_dir = pack, today, evidence_dir


def _issue(severity: str, pointer: str, rule: str, message: str, **extra: Any) -> Dict[str, Any]:
    return {"severity": severity, "pointer": pointer, "rule": rule, "message": message, **extra}


def matches(item: Dict[str, Any], when: Optional[Dict[str, List[Any]]]) -> bool:
    """True when every `field: [allowed values]` condition holds for the item."""
    return all(get_path(item, field) in allowed for field, allowed in (when or {}).items())


def _live(data: Any) -> List[tuple]:
    """(index, item) for the records of a list that are not archived (indexes stay the pack's own)."""
    return [(i, it) for i, it in enumerate(data or []) if not is_archived(it)]


def _check_required_values(data, ptr, rule, ctx):
    present = {get_path(item, rule["field"]) for _, item in _live(data)}
    return [_issue(rule.get("severity", "warning"), ptr, "required_values", f"no entry with {rule['field']} = {value}")
            for value in rule["values"] if value not in present]


def _check_expiry(data, ptr, rule, ctx):
    issues = []
    warn_days = int(rule.get("warn_within_days", 60))
    horizon = ctx.today + timedelta(days=warn_days)
    for idx, item in _live(data):
        if not matches(item, rule.get("when")) or item.get(rule.get("unless", "")):
            continue
        label = item.get("code") or item.get("evidence_id") or f"#{idx}"
        value = item.get(rule["field"])
        if value is None:
            issues.append(_issue("warning", f"{ptr}/{idx}", "expiry", f"{label}: no {rule['field']} recorded; validity cannot be checked"))
            continue
        earliest, latest = period(value)
        if latest < ctx.today:
            issues.append(_issue("critical", f"{ptr}/{idx}", "expiry", f"{label}: expired ({value})"))
        elif earliest <= horizon:
            when = f"expires {value}" if earliest == latest else f"expires during {value} (exact day unknown)"
            issues.append(_issue("warning", f"{ptr}/{idx}", "expiry", f"{label}: {when}, within {warn_days} days"))
    return issues


def _check_recommended(data, ptr, rule, ctx):
    items = data if isinstance(data, list) else [data]
    candidates = [(i, it) for i, it in _live(items) if isinstance(it, dict) and matches(it, rule.get("when"))]
    scope = ""
    if rule.get("when"):
        scope = " (" + ", ".join(f"{k}: {'/'.join(map(str, v))}" for k, v in rule["when"].items()) + ")"
    issues = []
    for field in rule["fields"]:
        missing = [i for i, it in candidates if is_empty(get_path(it, field))]
        if missing:
            issues.append(_issue(rule.get("severity", "warning"), ptr, "recommended",
                                 f"{len(missing)} of {len(candidates)} item(s){scope} missing {field}",
                                 items=[f"{ptr}/{i}" for i in missing]))
    return issues


def _check_min_items(data, ptr, rule, ctx):
    count = len(_live(data))
    if count < int(rule["min"]):
        return [_issue(rule.get("severity", "warning"), ptr, "min_items", f"{count} item(s); at least {rule['min']} expected")]
    return []


def _check_fiscal_years(data, ptr, rule, ctx):
    years = {item[rule["field"]]: item for _, item in _live(data)}
    if not years:
        return [_issue("critical", ptr, "fiscal_years", "no fiscal years recorded")]
    severity = rule.get("severity", "warning")
    latest = max(years, key=lambda fy: int(fy[2:]))
    issues = []
    for fy in (f"FY{int(latest[2:]) - n}" for n in range(int(rule["required"]))):
        item = years.get(fy)
        if item is None:
            issues.append(_issue(severity, ptr, "fiscal_years", f"{fy} not recorded ({rule['required']} consecutive years expected)"))
            continue
        missing = [f.split(".")[-1] for f in rule.get("complete_fields", []) if get_path(item, f) is None]
        if missing:
            issues.append(_issue(severity, ptr, "fiscal_years", f"{fy} incomplete: missing {', '.join(missing)}"))
    year_end = get_pointer(ctx.pack, rule.get("fiscal_year_end_pointer", ""))
    if year_end and months_between(fiscal_year_end(latest, year_end), ctx.today) > int(rule.get("stale_after_months", 18)):
        issues.append(_issue("warning", ptr, "fiscal_years", f"latest year {latest} is older than {rule['stale_after_months']} months"))
    return issues


def _check_files_exist(data, ptr, rule, ctx):
    missing = [f"{ptr}/{i}" for i, it in enumerate(data or []) if not (ctx.evidence_dir / str(it.get(rule["field"]))).is_file()]
    if missing:
        return [_issue(rule.get("severity", "warning"), ptr, "files_exist",
                       f"{len(missing)} of {len(data)} file(s) not found in {ctx.evidence_dir.name}/", items=missing)]
    return []


HEALTH_RULES: Dict[str, Callable[..., List[Dict[str, Any]]]] = {
    "required_values": _check_required_values,
    "expiry": _check_expiry,
    "recommended": _check_recommended,
    "min_items": _check_min_items,
    "fiscal_years": _check_fiscal_years,
    "files_exist": _check_files_exist,
}


def _walk_health(schema: Dict[str, Any], data: Any, ptr: str, ctx: HealthContext) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    for rule in schema.get("x-health") or []:
        check = HEALTH_RULES.get(rule.get("rule"))
        if check is None:
            raise ValueError(f"unknown x-health rule '{rule.get('rule')}' at {ptr or '/'}")
        issues += check(data, ptr, rule, ctx)
    if isinstance(data, dict):
        for key, sub in (schema.get("properties") or {}).items():
            if key in data:
                issues += _walk_health(sub, data[key], f"{ptr}/{key}", ctx)
    elif isinstance(data, list) and isinstance(schema.get("items"), dict):
        for idx, item in _live(data):
            issues += _walk_health(schema["items"], item, f"{ptr}/{idx}", ctx)
    return issues


def health_report(pack: Dict[str, Any], *, today: Optional[date] = None, evidence_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Data-health issues declared by the schema's x-health rules. Assumes a validated pack."""
    ctx = HealthContext(pack, today or date.today(), Path(evidence_dir) if evidence_dir else path("evidence_dir"))
    issues = _walk_health(load_schema(pack["meta"]["schema_version"]), pack, "", ctx)
    order = {"critical": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: (order.get(i["severity"], 3), i["pointer"]))
    counts = {severity: sum(1 for i in issues if i["severity"] == severity) for severity in order}
    return {
        "pack_version": pack["meta"]["pack_version"],
        "schema_version": pack["meta"]["schema_version"],
        "checked_on": ctx.today.isoformat(),
        "status": "critical" if counts["critical"] else ("warnings" if counts["warning"] else "healthy"),
        "counts": counts,
        "sections": {k: len(v) for k, v in pack.items() if isinstance(v, list)},
        "issues": issues,
    }
