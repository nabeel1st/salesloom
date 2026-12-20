"""Step 6: export (`output/<document>.docx`, optional `.pdf`, and `output/manifest.json`).

Approved sections in plan order, one file per proposal document. Internal markers (card ids) never reach the client file;
unresolved [INPUT NEEDED] items are printed in red. Blocking checks stop the export only when `export.require_clean` is true
(then an override reason exports anyway); otherwise their number is recorded in the manifest."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.proposal.checks import run_checks
from engines.proposal.retrieval import PROFILE
from engines.proposal.store import REPO_ROOT, Store, config, now_iso
from server.shared.io import load_yaml_safe

CARD_ID = re.compile(r"\s?\[(?:[a-z_]+(?:\.[a-z_]+)*):[A-Za-z0-9_.\-]+(?:\s*,\s*(?:[a-z_]+(?:\.[a-z_]+)*):[A-Za-z0-9_.\-]+)*\]")
INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[INPUT NEEDED[^\]]*\])")


class ExportBlocked(ValueError):
    def __init__(self, issues: List[Dict[str, Any]]) -> None:
        super().__init__(f"{len(issues)} blocking issue(s); fix them or export with an override reason.")
        self.issues = issues


def clean(markdown: str) -> str:
    """Removes internal markers: bracketed card ids and stray headings the writer added above the section."""
    return CARD_ID.sub("", markdown).strip()


def _branding() -> Dict[str, Any]:
    return load_yaml_safe(Path(__file__).with_name("branding.yaml")).get("branding", {})


def _company_name(knowledge, branding: Dict[str, Any]) -> str:
    card = knowledge.card("company:company", PROFILE) if knowledge else None
    if card and ":" in card["title"]:
        return card["title"].split(":", 1)[1].strip()
    return branding.get("company_name") or "Bidder"


def _add_inline(paragraph, text: str, rgb) -> None:
    from docx.shared import RGBColor

    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("[INPUT NEEDED"):
            run = paragraph.add_run(part)
            run.bold = True
            run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
        elif part.startswith("**"):
            paragraph.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*"):
            paragraph.add_run(part[1:-1]).italic = True
        else:
            paragraph.add_run(part)


def _table(doc, rows: List[List[str]], rgb) -> None:
    rows = [r for r in rows if not all(set(c.strip()) <= set("-: ") for c in r)]
    if not rows:
        return
    cols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=cols)
    table.style = "Table Grid"
    for i, row in enumerate(rows):
        for j in range(cols):
            cell = table.cell(i, j)
            cell.text = ""
            _add_inline(cell.paragraphs[0], (row[j] if j < len(row) else "").replace("**", "") if i == 0 else
                        (row[j] if j < len(row) else ""), rgb)
            if i == 0:
                for run in cell.paragraphs[0].runs:
                    run.bold = True


def _render_markdown(doc, markdown: str, rgb, accent) -> None:
    table: List[List[str]] = []
    for raw in markdown.splitlines() + [""]:
        line = raw.strip()
        if line.startswith("|") and line.endswith("|"):
            table.append([c.strip() for c in line.strip("|").split("|")])
            continue
        if table:
            _table(doc, table, rgb)
            table = []
        if not line or re.fullmatch(r"[-*_]{3,}", line):
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            sub = doc.add_heading(heading.group(2).strip(), level=2 if len(heading.group(1)) <= 3 else 3)  # level 1 = section title
            for run in sub.runs:
                run.font.color.rgb = accent
        elif re.match(r"^[-*+]\s+", line):
            _add_inline(_styled(doc, "List Bullet"), re.sub(r"^[-*+]\s+", "", line), rgb)
        elif re.match(r"^\d+[.)]\s+", line):
            _add_inline(_styled(doc, "List Number"), re.sub(r"^\d+[.)]\s+", "", line), rgb)
        elif line.startswith(">"):
            p = doc.add_paragraph()
            _add_inline(p, line.lstrip("> "), rgb)
            for run in p.runs:
                run.italic = True
        else:
            _add_inline(doc.add_paragraph(), line, rgb)


def _styled(doc, style: str):
    try:
        return doc.add_paragraph(style=style)
    except KeyError:
        return doc.add_paragraph()


def _toc(doc) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    run = doc.add_paragraph().add_run()
    for tag, text in (("begin", None), (None, 'TOC \\o "1-2" \\h \\z \\u'), ("separate", None), (None, None), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
            run._r.append(el)
        elif text:
            instr = OxmlElement("w:instrText")
            instr.set(qn("xml:space"), "preserve")
            instr.text = text
            run._r.append(instr)
        else:
            t = OxmlElement("w:t")
            t.text = "Right-click and choose Update Field to build the table of contents."
            run._r.append(t)


def _page_numbers(doc) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    p = doc.sections[0].footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    for tag, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
        else:
            el = OxmlElement("w:instrText")
            el.text = text
        run._r.append(el)


def _annexures(knowledge, sections: List[Dict[str, Any]]) -> List[str]:
    """Supporting documents behind the cards the proposal cites (external, attachable evidence only)."""
    if knowledge is None:
        return []
    ids: List[str] = []
    for section in sections:
        for claim in section.get("claims") or []:
            for card_id in claim.get("cards") or []:
                card = knowledge.card(card_id, PROFILE)
                ids += (card or {}).get("evidence_ids") or []
    titles = []
    for evidence_id in dict.fromkeys(ids):
        card = knowledge.card(f"evidence:{evidence_id}", PROFILE)
        if card:
            titles.append(card["title"].split(":", 1)[-1].strip())
    return titles


def render_docx(path: Path, title: str, plan: Dict[str, Any], sections: List[Dict[str, Any]], company: str,
                annexures: List[str], branding: Dict[str, Any]) -> None:
    import docx
    from docx.shared import Pt, RGBColor

    template = REPO_ROOT / str(branding.get("template_path") or "")
    doc = docx.Document(str(template)) if branding.get("template_path") and template.is_file() else docx.Document()
    def color(key: str, default: str) -> RGBColor:
        value = str(branding.get(key) or default)
        return RGBColor(*(int(value[i:i + 2], 16) for i in (0, 2, 4)))

    rgb, accent = color("primary_color_hex", "1B365D"), color("accent_color_hex", "2B6CB0")
    doc.styles["Normal"].font.name = branding.get("font_family", "Calibri")
    doc.styles["Normal"].font.size = Pt(int(branding.get("body_font_size_pt", 11)))

    heading = doc.add_heading(title, level=0)
    for run in heading.runs:
        run.font.color.rgb = rgb
    if branding.get("include_cover_page", True):
        brief = plan["brief"]
        for line in (brief.get("project_name"), f"Submitted to: {brief.get('client')}" if brief.get("client") else None,
                     f"Submitted by: {company}"):
            if line:
                doc.add_paragraph(str(line)).runs[0].font.size = Pt(13)
        doc.add_page_break()
    doc.add_heading("Contents", level=1)
    _toc(doc)
    doc.add_page_break()

    for number, section in enumerate(sections, start=1):
        h = doc.add_heading(f"{number}. {section['title']}", level=1)
        for run in h.runs:
            run.font.color.rgb = rgb
        _render_markdown(doc, clean(section.get("markdown") or ""), rgb, accent)
    if annexures:
        doc.add_heading(f"{len(sections) + 1}. Supporting Documents (Annexures)", level=1)
        for n, item in enumerate(annexures, start=1):
            _add_inline(_styled(doc, "List Number"), f"Annex {n}: {item}", rgb)
    _page_numbers(doc)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


def _to_pdf(docx_path: Path) -> Optional[Path]:
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not office:
        return None
    subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(docx_path.parent), str(docx_path)],
                   check=True, timeout=180, capture_output=True)
    pdf = docx_path.with_suffix(".pdf")
    return pdf if pdf.is_file() else None


def export_proposal(workspace: Path, knowledge, *, override_reason: str = "", actor: str = "",
                    formats: Optional[List[str]] = None, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = cfg or config()
    store = Store(workspace)
    plan = store.need("plan.json", "Export")
    checks = run_checks(workspace, knowledge, cfg=cfg)
    blocking = [i for i in checks["issues"] if i["severity"] == "blocking"]
    if blocking and cfg["export"].get("require_clean") and not override_reason.strip():
        raise ExportBlocked(blocking)

    branding = _branding()
    company = _company_name(knowledge, branding)
    formats = formats or cfg["export"]["formats"]
    files, versions, warnings = [], {}, []
    for doc in plan["documents"]:
        sections = [s for s in store.sections(plan) if s.get("document") == doc["id"]]
        if not sections:
            continue
        versions.update({s["id"]: s.get("version") for s in sections})
        annex = _annexures(knowledge, sections) if cfg["export"]["include_annexure_list"] and doc["id"] != "financial" else []
        name = re.sub(r"[^A-Za-z0-9]+", "_", doc["title"]).strip("_") + ".docx"
        target = store.output / name
        render_docx(target, doc["title"], plan, sections, company, annex, branding)
        files.append({"document": doc["id"], "format": "docx", "file": name,
                      "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "size_bytes": target.stat().st_size})
        if "pdf" in formats:
            pdf = _to_pdf(target)
            if pdf:
                files.append({"document": doc["id"], "format": "pdf", "file": pdf.name,
                              "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(), "size_bytes": pdf.stat().st_size})
            else:
                warnings.append("PDF skipped: LibreOffice (soffice) is not installed.")
    manifest = {"exported_at": now_iso(), "actor": actor or None, "files": files, "section_versions": versions,
                "override_reason": override_reason.strip() or None, "blocking_open": len(blocking),
                "knowledge_build": knowledge.manifest["signature"] if knowledge else None, "warnings": sorted(set(warnings))}
    store.output.mkdir(parents=True, exist_ok=True)
    (store.output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
