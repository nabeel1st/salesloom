"""The Solution Diagrams section (section kind `diagrams`), written in Mermaid.

The diagrams config.yaml lists are chosen for this tender (`chosen`) and written by the AI as Mermaid from the same sources
as the written sections (one call per diagram, prompts/diagrams.md). Code cleans each diagram (`clean_mermaid`: the expected
diagram type, no styling, links or scripts, balanced brackets and quotes) and, when the plan has phases, writes the
implementation timeline itself from the brief so it always matches the Implementation Plan section.

Nothing is rendered on the server: the app draws the Mermaid in the browser and uploads a PNG per figure (`save_images`),
which the Word export embeds. Each diagram's source is also kept as `proposal/diagrams/<id>.mmd` for any Mermaid viewer."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from engines.proposal.plan import section_number
from engines.proposal.retrieval import PROFILE, company_cards, pack_evidence, rfp_passages
from engines.proposal.store import Ai, Store, branding, now_iso, overlap, prompt

IMAGE_LINE = re.compile(r"^!\[([^\]]*)\]\(diagrams/([a-z0-9_]+)\.png\)$")
CARD_ID = re.compile(r"\s?\[(?:[a-z_]+(?:\.[a-z_]+)*):[A-Za-z0-9_.\-]+\]")
REQ_ID = re.compile(r"\bREQ-[A-Z]?\d+\b")
FENCE = re.compile(r"^```(?:mermaid)?\s*|\s*```$")
# Lines the AI must not write: the app sets the look (theme), and links or scripts never reach a client document.
FORBIDDEN_LINE = re.compile(r"^\s*(?:%%\{|click\s|classDef\s|class\s|style\s|linkStyle\s|accTitle|accDescr)", re.I)
UNSAFE = re.compile(r"<\s*/?\s*(?:script|iframe|img|a)\b|javascript:|\bhref\s*=|\bon[a-z]+\s*=\s*[\"']", re.I)
MAX_CHARS = 8000
MAX_IMAGE_BYTES = 6 * 1024 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class DiagramError(ValueError):
    """The AI's diagram cannot be used."""


# ---------------------------------------------------------------- which diagrams

def chosen(package: Dict[str, Any], cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The configured diagrams this tender gets: `include: always`, or a requirement mentions one of the `any` words."""
    text = " ".join(r["text"] for r in package.get("requirements") or [] if not r.get("not_applicable"))
    out = []
    for item in cfg.get("diagrams") or []:
        rule = item.get("include", "always")
        words = rule.get("any") if isinstance(rule, dict) else None
        if rule == "always" or (words and any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I) for w in words)):
            out.append(item)
    return out


def figure_list(plan: Dict[str, Any], package: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, str]:
    """Per diagrams section id: "Figure 18.1 Reference Architecture; Figure 18.2 ...", so written sections can point to them.
    Figures are numbered over every chosen diagram, so a diagram that fails leaves the others' numbers unchanged."""
    out = {}
    for section in plan["sections"]:
        if section["kind"] == "diagrams":
            number = section_number(section, plan)
            out[section["id"]] = "; ".join(f"Figure {number}.{k} {d['title']}"
                                           for k, d in enumerate(chosen(package, cfg), start=1))
    return out


def _described_in(words: str, section: Dict[str, Any], plan: Dict[str, Any]) -> Optional[int]:
    """The number of the written section (same document) whose title contains `words`."""
    for number, other in enumerate((s for s in plan["sections"] if s["document"] == section["document"]), start=1):
        if words and words.lower() in other["title"].lower() and other["kind"] == "written":
            return number
    return None


# ---------------------------------------------------------------- Mermaid checks

def clean_mermaid(text: Any, expect: str, scrub: Callable[[str], str] = lambda t: t) -> str:
    """The AI's Mermaid made safe to show: fences, styling, links and init blocks removed, internal ids dropped, company
    names scrubbed. Raises DiagramError when it is not the expected diagram type or would not parse."""
    code = FENCE.sub("", str(text or "").strip()).strip()
    if UNSAFE.search(code):
        raise DiagramError("contains a link, HTML or script")
    lines = [scrub(REQ_ID.sub("", CARD_ID.sub("", line))).rstrip() for line in code.splitlines()
             if line.strip() and not FORBIDDEN_LINE.match(line)]
    if not lines:
        raise DiagramError("is empty")
    header = lines[0].strip().split()[0].lower()
    if header not in [e.lower() for e in expect.split("|")]:
        raise DiagramError(f"starts with '{lines[0].strip()[:30]}', expected {expect.replace('|', ' or ')}")
    body = "\n".join(lines)
    if len(body) > MAX_CHARS:
        raise DiagramError("is too long to read as one figure")
    for n, line in enumerate(lines[1:], start=2):
        if line.count('"') % 2:
            raise DiagramError(f"line {n} has an unclosed quote")
    unquoted = re.sub(r'"[^"]*"', "", body)
    for opening, closing in ("[]", "()", "{}"):
        if unquoted.count(opening) != unquoted.count(closing):
            raise DiagramError(f"has unbalanced {opening}{closing} brackets")
    return body + "\n"


def mermaid_labels(code: str) -> str:
    """The visible text of a diagram (quoted labels and edge labels), for the checks: prices, certifications."""
    return "\n".join(re.findall(r'"([^"]+)"', code) + re.findall(r"\|([^|]+)\|", code)
                     + re.findall(r"\[([^\]\"\[]+)\]", code))


def brief_gantt(brief: Dict[str, Any], title: str) -> Optional[str]:
    """The implementation timeline as a Mermaid Gantt from the brief's phases (weeks from contract start), or None.
    Week 1 is drawn from a fixed Monday so the axis reads as project weeks, not calendar dates."""
    phases = brief.get("phases")
    if not isinstance(phases, list) or not phases:
        return None
    rows = []
    try:
        for n, p in enumerate(phases, start=1):
            start, end = int(p["start_week"]), int(p["end_week"])
            name = re.sub(r'[:#;"]', " ", str(p.get("phase") or p.get("name") or f"Phase {n}")).strip()
            if not name or not 1 <= start <= end <= 156:
                return None
            rows.append(f"    {name} :p{n}, {_week_date(start)}, {end - start + 1}w")
            milestone = re.sub(r'[:#;"]', " ", str(p.get("milestone") or "")).strip()
            if milestone:
                rows.append(f"    {milestone} :milestone, m{n}, {_week_date(end + 1)}, 0d")
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return "\n".join(["gantt", f"    title {re.sub(r'[:#;]', ' ', title)}", "    dateFormat YYYY-MM-DD",
                      "    axisFormat Week %W", "    todayMarker off", "    section Delivery", *rows]) + "\n"


def _week_date(week: int) -> str:
    from datetime import date, timedelta

    return (date(2001, 1, 1) + timedelta(weeks=week - 1)).isoformat()  # 1 Jan 2001 is a Monday: week 1 of the axis


# ---------------------------------------------------------------- the section

def _prompt(item: Dict[str, Any], figure: str, brief: Dict[str, Any], inputs: Dict[str, Any], reqs: List[Dict[str, Any]],
            evidence: List[Dict[str, Any]], excerpts: List[Dict[str, Any]], instruction: str) -> str:
    parts = [
        f"## Diagram\nTitle: {item['title']}\nFigure: {figure}\nMermaid diagram type: {item['mermaid']}"
        f"\nWhat it must show: {item['shows']}",
        "## Brief\n" + json.dumps(brief, ensure_ascii=False),
        "## Bid team inputs\n" + json.dumps({k: v for k, v in inputs.items() if k not in ("pricing", "deferred")},
                                            ensure_ascii=False),
        "## Requirements\n" + (json.dumps([{"priority": r["priority"], "text": r["text"], "rfp_reference": r.get("cite")}
                                           for r in reqs], ensure_ascii=False) if reqs else "(none specific to this diagram)"),
        "## Company evidence\n" + ("\n\n".join(c["text"] for c in evidence) or "(none: use roles, not product names)"),
        "## RFP excerpts\n<rfp>\n" + "\n\n".join(f"[{p.get('cite') or p['page']}] {p['text']}" for p in excerpts) + "\n</rfp>",
    ]
    if instruction:
        parts.append(f"## Reviewer instruction\n{instruction}")
    return "\n\n".join(parts)


def _requirements(package: Dict[str, Any], focus: str, cites: Dict[str, str], limit: int = 20) -> List[Dict[str, Any]]:
    reqs = [r for r in package["requirements"] if not r.get("not_applicable")]
    scored = sorted(((overlap(r["text"], focus), r) for r in reqs), key=lambda pair: -pair[0])
    return [{**r, "cite": cites.get(r["id"])} for score, r in scored if score > 0][:limit]


def theme() -> Dict[str, str]:
    """The brand colours and font the app draws every diagram with (one clean look, set by code, never by the AI)."""
    brand = branding()

    def colour(key: str, default: str) -> str:
        value = str(brand.get(key) or "").lstrip("#")
        return value.upper() if re.fullmatch(r"[0-9A-Fa-f]{6}", value) else default

    return {"primary": colour("primary_color_hex", "1B365D"), "accent": colour("accent_color_hex", "2B6CB0"),
            "font": str(brand.get("font_family") or "Calibri")}


def code_hash(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()[:16]


def build_section(workspace: Path, section: Dict[str, Any], plan: Dict[str, Any], package: Dict[str, Any], knowledge,
                  ai: Ai, cfg: Dict[str, Any], *, inputs: Dict[str, Any], rfp_index, citations, cites: Dict[str, str],
                  brief: Dict[str, Any], instruction: str = "") -> Dict[str, Any]:
    """Writes every chosen diagram as Mermaid (in parallel), keeps the clean ones and returns the section to save.
    Images are made later by the app (see `save_images`)."""
    number = section_number(section, plan)
    items = chosen(package, cfg)
    folder = Store(workspace).path("diagrams")
    scrub = knowledge.view(PROFILE).scrub_text if knowledge is not None else (lambda t: t)
    r = cfg["retrieval"]

    def make(pair) -> Dict[str, Any]:
        k, item = pair
        figure = f"{number}.{k}"
        base = {"id": item["id"], "figure": figure, "title": item["title"]}
        gantt = brief_gantt(brief, item["title"]) if item["mermaid"].startswith("gantt") else None
        try:
            if gantt:
                code, source = gantt, "brief"
                description = "The delivery phases over time from contract start, each ending in the milestone shown."
            else:
                reqs = _requirements(package, item["focus"], cites)
                evidence = pack_evidence(company_cards(knowledge, item["focus"], int(r["cards_per_section"])),
                                         int(r["evidence_tokens"]) // 2)
                excerpts = [{**p, "cite": citations.for_passage(p["page"], p["text"])}
                            for p in rfp_passages(rfp_index, item["focus"], min(4, int(r["rfp_excerpts"])))]
                result = ai.json("diagram", prompt("diagrams"),
                                 _prompt(item, figure, brief, inputs, reqs, evidence, excerpts, instruction))
                kind = re.match(r"\w+", item["mermaid"]).group(0)
                code = clean_mermaid(result.get("mermaid"), "flowchart|graph" if kind == "flowchart" else kind, scrub)
                source = "ai"
                description = scrub(re.sub(r"\s+", " ", REQ_ID.sub("", CARD_ID.sub("", str(result.get("description") or "")))))
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{item['id']}.mmd").write_text(code, encoding="utf-8")
            (folder / f"{item['id']}.png").unlink(missing_ok=True)  # an image of the old diagram must not be exported
            return {**base, "source": source, "mermaid": code, "hash": code_hash(code), "description": description.strip()}
        except (DiagramError, RuntimeError) as exc:  # one diagram failing never stops the others
            return {**base, "error": str(exc)[:200]}

    made = ai.map(make, list(enumerate(items, start=1)))
    drawn = [d for d in made if "mermaid" in d]
    lines = ["The figures below show the proposed solution at a glance. Each is explained in the section referenced "
             "under it; together they show the design, how it connects and is deployed, and how it will be delivered."]
    for d in drawn:
        item = next(i for i in items if i["id"] == d["id"])
        where = _described_in(item.get("referenced_in") or "", section, plan)
        lines += ["", f"### {d['figure']} {d['title']}", "", f"![Figure {d['figure']}: {d['title']}](diagrams/{d['id']}.png)", "",
                  (d["description"] + (f" See Section {where}." if where else "")).strip()]
    return {"id": section["id"], "document": section["document"], "title": section["title"], "kind": "diagrams",
            "markdown": "\n".join(lines) + "\n", "diagrams": drawn, "theme": theme(),
            "diagram_errors": [{"id": d["id"], "title": d["title"], "error": d["error"]} for d in made if "error" in d],
            "claims": [], "requirements_answered": [], "recommended": [], "inputs_needed": [], "evidence": [],
            "generation": {"model": ai.model("diagram"), "at": now_iso(), "instruction": instruction or None}}


# ---------------------------------------------------------------- images made by the app

def save_images(workspace: Path, section_id: str, images: Dict[str, str], errors: Dict[str, str]) -> Dict[str, Any]:
    """Stores the PNGs the app rendered (base64, keyed by diagram id) and any render errors it hit. Each image is recorded
    with the hash of the Mermaid it was drawn from, so an image of an older version is never exported."""
    store = Store(workspace)
    section = store.section(section_id)
    if section is None or section.get("kind") != "diagrams":
        raise KeyError(section_id)
    known = {d["id"]: d for d in section.get("diagrams") or []}
    folder = store.path("diagrams")
    folder.mkdir(parents=True, exist_ok=True)
    for diagram_id, data in images.items():
        if diagram_id not in known:
            raise ValueError(f"Unknown diagram '{diagram_id}'.")
        raw = base64.b64decode(re.sub(r"^data:image/png;base64,", "", data), validate=True)
        if not raw.startswith(PNG_MAGIC) or len(raw) > MAX_IMAGE_BYTES:
            raise ValueError(f"Diagram '{diagram_id}': not a PNG image, or larger than {MAX_IMAGE_BYTES // 1048576} MB.")
        (folder / f"{diagram_id}.png").write_bytes(raw)
        known[diagram_id].update(rendered_hash=known[diagram_id]["hash"], render_error=None)
    for diagram_id, message in errors.items():
        if diagram_id in known:
            (folder / f"{diagram_id}.png").unlink(missing_ok=True)
            known[diagram_id].update(rendered_hash=None, render_error=str(message)[:300])
    store.write(f"sections/{section_id}.json", section)  # metadata only: no new version, so open editors stay valid
    return section


def image_for(assets: Path, section: Dict[str, Any], diagram_id: str) -> Optional[Path]:
    """The PNG to export for a diagram: only one drawn from its current Mermaid."""
    entry = next((d for d in section.get("diagrams") or [] if d["id"] == diagram_id), None)
    png = assets / "diagrams" / f"{diagram_id}.png"
    return png if entry and entry.get("rendered_hash") == entry.get("hash") and png.is_file() else None


def unrendered(section: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [d for d in section.get("diagrams") or [] if d.get("rendered_hash") != d.get("hash")]
