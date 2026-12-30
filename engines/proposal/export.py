"""Step 6: export (`output/<document>.docx`, optional `.pdf`, and `output/manifest.json`).

Approved sections in plan order, one file per proposal document. Internal markers (card ids) never reach the client file;
unresolved [INPUT NEEDED] items are printed in red. Blocking checks stop the export only when `export.require_clean` is true
(then an override reason exports anyway); otherwise their number is recorded in the manifest.

Layout follows the company's reference proposals (rfp-reference/): a cover page with a submission table, a "How to read"
page for technical volumes, contents, one numbered section per page with a rule under its title, shaded table headers,
callout boxes for quoted lines, a running header and "Page X of Y" footer, and a sign-off block where the outline asks."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from engines.proposal.checks import run_checks
from engines.proposal.diagrams import IMAGE_LINE, image_for
from engines.proposal.tidy import Tidy
from engines.proposal.retrieval import PROFILE
from engines.proposal.store import REPO_ROOT, Store, branding, config, now_iso

CARD_ID = re.compile(r"\s?\[(?:[a-z_]+(?:\.[a-z_]+)*):[A-Za-z0-9_.\-]+(?:\s*,\s*(?:[a-z_]+(?:\.[a-z_]+)*):[A-Za-z0-9_.\-]+)*\]")
PLACEHOLDER = re.compile(r"\[(?!INPUT NEEDED)[^\[\]\n]{1,80}\]")
INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[INPUT NEEDED[^\]]*\]|\[(?!INPUT NEEDED)[^\[\]\n]{1,80}\](?!\())")
INPUT_NEEDED_RED = "C00000"
PLACEHOLDER_FILL = "E1AD01"   # mustard yellow: a value the bid team must complete before issue
PLACEHOLDER_TEXT = "1F1A00"
CALLOUT = re.compile(r"^\*\*(.{2,60}?)\*\*\s*:?\s*(.*)$")
MUTED = "6B7280"
TABLE_PT = 9.5


class ExportBlocked(ValueError):
    def __init__(self, issues: List[Dict[str, Any]]) -> None:
        super().__init__(f"{len(issues)} blocking issue(s); fix them or export with an override reason.")
        self.issues = issues


def clean(markdown: str) -> str:
    """Removes internal markers (bracketed card ids) and characters Word renders in a fallback font
    (non-breaking hyphens, narrow spaces), which change the font mid-sentence."""
    text = CARD_ID.sub("", markdown).replace("\u2011", "-").replace("\u2010", "-").replace("\u202f", " ")
    return text.strip()


def _company_name(knowledge, branding: Dict[str, Any]) -> str:
    card = knowledge.card("company:company", PROFILE) if knowledge else None
    if card and ":" in card["title"]:
        return card["title"].split(":", 1)[1].strip()
    return branding.get("company_name") or "Bidder"


# ---------------------------------------------------------------- colours and low-level Word XML

class Colors:
    def __init__(self, branding: Dict[str, Any]) -> None:
        self.primary = self._hex(branding.get("primary_color_hex"), "1B365D")
        self.accent = self._hex(branding.get("accent_color_hex"), "2B6CB0")
        self.band = self.tint(self.primary, 0.94)       # zebra rows, cover labels
        self.callout = self.tint(self.primary, 0.92)
        self.border = self.tint(self.primary, 0.78)

    @staticmethod
    def _hex(value: Any, default: str) -> str:
        value = str(value or "").lstrip("#").upper()
        return value if re.fullmatch(r"[0-9A-F]{6}", value) else default

    @staticmethod
    def tint(hexstr: str, amount: float) -> str:
        """Mixes a colour with white: 0 = the colour, 1 = white."""
        return "".join(f"{round(c + (255 - c) * amount):02X}" for c in (int(hexstr[i:i + 2], 16) for i in (0, 2, 4)))

    @staticmethod
    def rgb(hexstr: str):
        from docx.shared import RGBColor

        return RGBColor(*(int(hexstr[i:i + 2], 16) for i in (0, 2, 4)))


def _el(tag: str, **attrs: str):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    el = OxmlElement(tag)
    for key, value in attrs.items():
        el.set(qn(f"w:{key}"), value)
    return el


def _shade(cell, fill: str) -> None:
    from docx.oxml.ns import qn

    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    tc_pr.append(_el("w:shd", val="clear", color="auto", fill=fill))


def _borders(table, color: str, left: Optional[tuple] = None) -> None:
    """Thin borders in one colour; `left` = (colour, size in eighths of a point) draws a thick bar (callouts)."""
    from docx.oxml.ns import qn

    tbl_pr = table._tbl.tblPr
    for old in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(old)
    borders = _el("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        thick = left if left and edge == "left" else None
        borders.append(_el(f"w:{edge}", val="single", sz=str(thick[1] if thick else 4), space="0",
                           color=thick[0] if thick else color))
    tbl_pr.insert_element_before(borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption",
                                 "w:tblDescription", "w:tblPrChange")


def _rule(paragraph, color: str, size: int = 8) -> None:
    """A line under a paragraph (section titles, cover)."""
    p_pr = paragraph._p.get_or_add_pPr()
    border = _el("w:pBdr")
    border.append(_el("w:bottom", val="single", sz=str(size), space="4", color=color))
    p_pr.insert_element_before(border, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
                               "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi",
                               "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing",
                               "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
                               "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
                               "w:pPrChange")


def _field(run, instruction: str, placeholder: str = "") -> None:
    run._r.append(_el("w:fldChar", fldCharType="begin"))
    instr = _el("w:instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instr.text = instruction
    run._r.append(instr)
    run._r.append(_el("w:fldChar", fldCharType="separate"))
    if placeholder:
        text = _el("w:t")
        text.text = placeholder
        run._r.append(text)
    run._r.append(_el("w:fldChar", fldCharType="end"))


def _style_runs(paragraph, size: Optional[float] = None, color: Optional[str] = None, bold: Optional[bool] = None) -> None:
    from docx.shared import Pt

    for run in paragraph.runs:
        if size:
            run.font.size = Pt(size)
        if color and run.font.color.rgb is None:
            run.font.color.rgb = Colors.rgb(color)
        if bold is not None:
            run.bold = bold


# ---------------------------------------------------------------- markdown to Word

def _highlight(run, fill: str) -> None:
    """Shades the run's background (Word's own highlight palette has no mustard)."""
    r_pr = run._r.get_or_add_rPr()
    r_pr.insert_element_before(_el("w:shd", val="clear", color="auto", fill=fill), "w:fitText", "w:vertAlign", "w:rtl",
                               "w:cs", "w:em", "w:lang", "w:eastAsianLayout", "w:specVanish", "w:oMath")


def _add_inline(paragraph, text: str, rgb=None, bold: bool = False) -> None:
    """Markdown bold/italic to runs. [INPUT NEEDED: ...] prints red; any other [Placeholder] on mustard yellow, so the bid
    team sees every value still to be completed before the proposal is issued."""
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("[INPUT NEEDED"):
            run = paragraph.add_run(part)
            run.bold = True
            run.font.color.rgb = Colors.rgb(INPUT_NEEDED_RED)
        elif PLACEHOLDER.fullmatch(part):
            run = paragraph.add_run(part)
            run.bold = True
            run.font.color.rgb = Colors.rgb(PLACEHOLDER_TEXT)
            _highlight(run, PLACEHOLDER_FILL)
        elif part.startswith("**") and part.endswith("**") and len(part) > 4:
            _add_inline(paragraph, part[2:-2], rgb, bold=True)
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            paragraph.add_run(part[1:-1]).italic = True
            paragraph.runs[-1].bold = bold or None
        else:
            paragraph.add_run(part).bold = bold or None


def _table(doc, rows: List[List[str]], colors: Colors, label_column: bool = False) -> None:
    """A table with a shaded header row and banded body rows. `label_column`: no header row; the first column is a
    shaded label (cover and sign-off tables)."""
    from docx.shared import Pt

    rows = [r for r in rows if not all(set(c.strip()) <= set("-: ") for c in r)]
    if not rows:
        return
    cols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=cols)
    try:
        table.style = "Table Grid"
    except (KeyError, ValueError):
        pass
    _borders(table, colors.border)
    _widths(doc, table, rows, cols, label_column)
    # cells read row by row: python-docx's table.cell(i, j) rebuilds the whole grid on every call (quadratic in size)
    for i, (row, cells) in enumerate(zip(rows, (r.cells for r in table.rows))):
        header = i == 0 and not label_column
        for j, cell in enumerate(cells):
            cell.text = ""
            text = row[j] if j < len(row) else ""
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(2)
            _add_inline(paragraph, text.replace("**", "") if header else text)
            if header:
                _shade(cell, colors.primary)
                _style_runs(paragraph, TABLE_PT, "FFFFFF", bold=True)
            elif label_column and j == 0:
                _shade(cell, colors.band)
                _style_runs(paragraph, TABLE_PT + 0.5, colors.primary, bold=True)
            else:
                if not label_column and i % 2 == 0:
                    _shade(cell, colors.band)
                _style_runs(paragraph, TABLE_PT + (0.5 if label_column else 0))
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _widths(doc, table, rows: List[List[str]], cols: int, label_column: bool) -> None:
    """Column widths from the text: wide for long prose, never narrower than the column's longest word
    (Word's own autofit squeezes short id columns until "REQ-M01" wraps letter by letter)."""
    section = doc.sections[-1]
    total = int(section.page_width - section.left_margin - section.right_margin)
    if label_column and cols == 2:
        widths = [int(total * 0.35), total - int(total * 0.35)]
    else:
        char, padding = int(TABLE_PT * 0.55 * 12700), 150000  # EMU: an average character at the table size; cell margins
        minimum, share = [], []
        for j in range(cols):
            texts = [re.sub(r"\*\*|\[INPUT NEEDED[^\]]*\]", "", r[j] if j < len(r) else "") for r in rows]
            longest = max((len(w) for t in texts for w in t.split()), default=3)
            minimum.append(min(longest + 1, 18) * char + padding)
            share.append(min(sum(len(t) for t in texts) / max(len(texts), 1), 200.0) + 1)
        spare = total - sum(minimum)
        if spare <= 0:
            widths = [int(m * total / sum(minimum)) for m in minimum]
        else:
            widths = [int(m + spare * s / sum(share)) for m, s in zip(minimum, share)]
    table.autofit = False
    for row in table.rows:
        for cell, width in zip(row.cells, widths):
            cell.width = width


def _callout(doc, text: str, colors: Colors) -> None:
    """A shaded box with an accent bar: "**TITLE:** body" from a quoted markdown line."""
    from docx.shared import Pt

    match = CALLOUT.match(text.strip())
    title, body = (match.group(1).strip().rstrip(":").upper(), match.group(2).strip()) if match else ("", text.strip())
    table = doc.add_table(rows=1, cols=1)
    _borders(table, colors.border, left=(colors.accent, 24))
    cell = table.cell(0, 0)
    _shade(cell, colors.callout)
    paragraph = cell.paragraphs[0]
    if title:
        paragraph.add_run(title)
        _style_runs(paragraph, 9.5, colors.primary, bold=True)
        paragraph.paragraph_format.space_after = Pt(2)
        paragraph = cell.add_paragraph()
    _add_inline(paragraph, body)
    _style_runs(paragraph, 10)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _figure(doc, caption: str, image: Optional[Path], colors: Colors) -> None:
    """A full-width diagram with its caption below; a red placeholder when the app has not drawn its current version."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    section = doc.sections[-1]
    if image is not None:
        from docx.shared import Emu
        from PIL import Image

        with Image.open(image) as png:  # drawn by the app at 2x the diagram's size: its own size is half, at 96 px per inch
            natural = Emu(int(png.width / 2 / 96 * 914400))
        picture = doc.add_paragraph()
        picture.alignment = WD_ALIGN_PARAGRAPH.CENTER
        picture.paragraph_format.keep_with_next = True
        picture.add_run().add_picture(str(image), width=min(natural, section.page_width - section.left_margin
                                                            - section.right_margin))
    else:
        _add_inline(doc.add_paragraph(), f"[INPUT NEEDED: open the Solution Diagrams section in the app to draw {caption}]")
    note = doc.add_paragraph()
    note.alignment = WD_ALIGN_PARAGRAPH.CENTER
    note.paragraph_format.space_after = Pt(10)
    note.add_run(caption)
    _style_runs(note, 9.5, MUTED)
    for run in note.runs:
        run.italic = True


def _render_markdown(doc, markdown: str, colors: Colors, figure: Optional[Callable[[str], Optional[Path]]] = None) -> None:
    """Markdown to Word. `figure(diagram_id)` gives the image for a diagram line "![Figure 18.1: Title](diagrams/<id>.png)"."""
    table: List[List[str]] = []
    quote: List[str] = []
    for raw in markdown.splitlines() + [""]:
        line = raw.strip()
        image_line = IMAGE_LINE.match(line)
        if image_line:
            _figure(doc, image_line.group(1), figure(image_line.group(2)) if figure else None, colors)
            continue
        if line.startswith("|") and line.count("|") >= 2:  # a row, even when its closing "|" is missing
            table.append([c.strip() for c in line.strip("|").split("|")])
            continue
        if table:
            _table(doc, table, colors)
            table = []
        if line.startswith(">"):
            quote.append(line.lstrip("> ").strip())
            continue
        if quote:
            _callout(doc, " ".join(q for q in quote if q), colors)
            quote = []
        if not line or re.fullmatch(r"[-*_]{3,}", line):
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            sub = doc.add_heading(heading.group(2).strip(), level=2 if len(heading.group(1)) <= 3 else 3)  # level 1 = section title
            for run in sub.runs:
                run.font.color.rgb = Colors.rgb(colors.primary if len(heading.group(1)) <= 3 else colors.accent)
        elif re.match(r"^[-*+]\s+", line):
            _add_inline(_styled(doc, "List Bullet"), re.sub(r"^[-*+]\s+", "", line))
        elif re.match(r"^\d+[.)]\s+", line):
            _add_inline(_styled(doc, "List Number"), re.sub(r"^\d+[.)]\s+", "", line))
        else:
            _add_inline(doc.add_paragraph(), line)


def _styled(doc, style: str):
    try:
        return doc.add_paragraph(style=style)
    except KeyError:
        return doc.add_paragraph()


# ---------------------------------------------------------------- page furniture

def _section_heading(doc, text: str, colors: Colors, new_page: bool = True):
    from docx.shared import Pt

    heading = doc.add_heading(text, level=1)
    heading.paragraph_format.page_break_before = new_page
    heading.paragraph_format.space_after = Pt(12)
    for run in heading.runs:
        run.font.color.rgb = Colors.rgb(colors.primary)
    _rule(heading, colors.primary, 12)
    return heading


def _header_footer(doc, info: Dict[str, str]) -> None:
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.shared import Pt, Twips

    section = doc.sections[0]
    section.different_first_page_header_footer = True  # a clean cover page
    width = section.page_width - section.left_margin - section.right_margin

    def line(paragraph, left: str, right: str, page_field: bool = False) -> None:
        paragraph.text = ""
        stops = paragraph.paragraph_format.tab_stops
        for inherited in (4680, 9360):  # the Header/Footer styles' centre and right tabs, which would catch the text
            stops.add_tab_stop(Twips(inherited), WD_TAB_ALIGNMENT.CLEAR)
        stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT)
        paragraph.add_run(f"{left}\t{right}")
        if page_field:
            _field(paragraph.add_run(), "PAGE", "1")
            paragraph.add_run(" of ")
            _field(paragraph.add_run(), "NUMPAGES", "1")
        for run in paragraph.runs:
            run.font.size = Pt(8)
            run.font.color.rgb = Colors.rgb(MUTED)

    header = section.header.paragraphs[0]
    if not header.text.strip():  # a company template may bring its own header
        line(header, f"{info['company']}  ·  {info['volume_short']}", "CONFIDENTIAL")
    footer = section.footer.paragraphs[0]
    if not footer.text.strip():
        line(footer, f"Submitted to {info['client']}" if info["client"] else info["project"], "Page ", page_field=True)


def _cover(doc, info: Dict[str, str], colors: Colors) -> None:
    from docx.shared import Pt

    kicker = doc.add_paragraph()
    kicker.paragraph_format.space_before = Pt(72)
    kicker.add_run("RESPONSE TO REQUEST FOR PROPOSAL")
    _style_runs(kicker, 10, colors.accent, bold=True)
    title = doc.add_paragraph()
    title.add_run(info["project"] or info["volume_short"])
    _style_runs(title, 24, colors.primary, bold=True)
    volume = doc.add_paragraph()
    volume.add_run(info["volume_name"])
    _style_runs(volume, 14, MUTED)
    _rule(volume, colors.primary, 12)
    volume.paragraph_format.space_after = Pt(24)
    rows = [["Submitted to", info["client"]], ["Submitted by", info["company"]], ["RFP reference", info["project"]],
            ["Tender number", info["tender_no"]], ["Proposal volume", info["volume"]], ["Proposal date", info["date"]],
            ["Pricing", info["pricing"]]]
    _table(doc, [r for r in rows if r[1]], colors, label_column=True)
    notice = doc.add_paragraph()
    notice.add_run(f"CONFIDENTIAL. This document is submitted in confidence in response to the RFP"
                   f"{' issued by ' + info['client'] if info['client'] else ''}. It contains commercially sensitive and "
                   "proprietary information and may not be reproduced or disclosed to any third party without prior "
                   "written consent.")
    _style_runs(notice, 8.5, MUTED)
    for run in notice.runs:
        run.italic = True


def _reading_guide(doc, info: Dict[str, str], sections: List[Dict[str, Any]], colors: Colors) -> None:
    plan_section = next((n for n, s in enumerate(sections, start=1) if "implementation" in s["title"].lower()), None)
    client = info["client_short"]
    _section_heading(doc, "How to Read This Proposal", colors)
    doc.add_paragraph("Reading conventions used in this document.")
    _table(doc, [
        ["Convention", "Meaning"],
        ["RFP references", f"Each requirement is cited where it appears in the {client} RFP"
                           f"{' ' + info['tender_no'] if info['tender_no'] else ''}: clause number (§), heading and page, "
                           "e.g. \"RFP §2.3.2 Text-to-Speech, p.8\". Where the RFP has no clause numbers, the heading "
                           "and page are given. \"Our proposal\" marks a commitment the RFP does not itself set."],
        ["Section N", "A section of this proposal."],
        ["Commitment", "Offered as a contractual undertaking, capable of being written into the service-level schedule "
                       "of the resulting agreement."],
        ["Benchmark", "An indicative figure we target or have measured elsewhere. It is not by itself a contractual "
                      "commitment until validated at acceptance."],
        ["Dependency", f"An item requiring action, data or access from {client}."
                       + (f" Dependencies are consolidated in Section {plan_section}." if plan_section else "")],
        ["[Bracketed text]", f"Highlighted in yellow: details to be completed from {info['company']} records before "
                             "issue. Placeholders do not change any commitment in this document."],
        ["[INPUT NEEDED: ...]", "Printed in red: a decision or document the bid team must supply before issue."],
    ], colors)


def _sign_off(doc, number: int, info: Dict[str, str], colors: Colors) -> None:
    _section_heading(doc, f"{number}. Acceptance and Sign-Off", colors)
    doc.add_paragraph("Signature mechanics and legal effect are finalised as part of contracting.")
    from docx.shared import Pt

    labels = ("Authorised signatory", "Title", "Signature", "Date", "Company stamp")
    _table(doc, [[f"For {info['company']}", f"For {info['client'] or 'the client'}"]]
           + [[f"{label}:", f"{label}:"] for label in labels], colors)
    for row in doc.tables[-1].rows[1:]:
        row.height = Pt(30)  # room to sign


def _toc(doc) -> None:
    _field(doc.add_paragraph().add_run(), 'TOC \\o "1-2" \\h \\z \\u',
           "Right-click and choose Update Field to build the table of contents.")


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


def _evidence_list(doc, annexures: List[str], colors: Colors) -> None:
    heading = doc.add_heading("Supporting evidence cited in this proposal", level=2)
    for run in heading.runs:
        run.font.color.rgb = Colors.rgb(colors.primary)
    _table(doc, [["Ref", "Document", "Status"]] + [[f"Annex {n}", item, "Attached"] for n, item in enumerate(annexures, 1)],
           colors)


def _short_client(client: str) -> str:
    """'Financial Monitoring Unit (FMU), Ministry of ...' -> 'FMU'; otherwise the name before the first comma."""
    acronym = re.search(r"\(([A-Z][A-Za-z&.]{1,12})\)", client or "")
    return acronym.group(1) if acronym else (client or "the client").split(",")[0].strip()


def _volume_name(volume: str) -> str:
    return re.sub(r"^Volume\s+[IVX\d]+\s*[-–—]\s*", "", volume or "").strip()


def render_docx(path: Path, title: str, plan: Dict[str, Any], sections: List[Dict[str, Any]], company: str,
                annexures: List[str], branding: Dict[str, Any], *, document_id: str = "", tender: Optional[Dict[str, Any]] = None,
                layout: Optional[Dict[str, Any]] = None, assets: Optional[Path] = None) -> None:
    """`assets`: the proposal folder holding `diagrams/<id>.png`, the images the app drew for the Solution Diagrams."""
    import docx
    from docx.shared import Pt

    layout = layout or {}
    tender = tender or {}
    template = REPO_ROOT / str(branding.get("template_path") or "")
    doc = docx.Document(str(template)) if branding.get("template_path") and template.is_file() else docx.Document()
    colors = Colors(branding)
    doc.styles["Normal"].font.name = branding.get("font_family", "Calibri")
    doc.styles["Normal"].font.size = Pt(int(branding.get("body_font_size_pt", 11)))

    brief = plan.get("brief") or {}
    client = str(brief.get("client") or tender.get("client") or "")
    price_at = next((n for n, s in enumerate(sections, start=1) if s.get("kind") == "price_table"), None)
    has_financial = any(d["id"] == "financial" for d in plan.get("documents") or [])
    volume = str(layout.get("volume") or title)
    info = {
        "company": company, "client": client, "client_short": _short_client(client),
        "project": str(brief.get("project_name") or tender.get("title") or ""),
        "tender_no": str(tender.get("tender_no") or ""), "volume": volume,
        "volume_name": _volume_name(volume) or title, "volume_short": title,
        "date": datetime.now().strftime("%d %B %Y").lstrip("0"),
        "pricing": (f"Section {price_at} - Price Schedule" if price_at else
                    "Submitted separately in the Financial Proposal" if has_financial and document_id != "financial" else ""),
    }

    if branding.get("include_cover_page", True):
        _cover(doc, info, colors)
    if layout.get("reading_guide"):
        _reading_guide(doc, info, sections, colors)
    _section_heading(doc, "Contents", colors, new_page=bool(branding.get("include_cover_page", True)
                                                             or layout.get("reading_guide")))
    _toc(doc)

    annex_at = next((n for n, s in enumerate(sections, start=1) if "annex" in s["title"].lower()), None)
    for number, section in enumerate(sections, start=1):
        _section_heading(doc, f"{number}. {section['title']}", colors)
        _render_markdown(doc, clean(section.get("markdown") or ""), colors,
                         figure=(lambda diagram_id, s=section: image_for(assets, s, diagram_id)) if assets else None)
        if annexures and number == annex_at:
            _evidence_list(doc, annexures, colors)
    number = len(sections)
    if annexures and not annex_at:
        number += 1
        _section_heading(doc, f"{number}. Supporting Documents (Annexures)", colors)
        _evidence_list(doc, annexures, colors)
    if layout.get("sign_off"):
        _sign_off(doc, number + 1, info, colors)
    _header_footer(doc, info)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


FILE_TAGS = {"technical": "TP", "financial": "FP"}


def proposal_file_name(document_id: str, tender: Dict[str, Any], plan: Dict[str, Any]) -> str:
    """The RFP's own name, tagged by volume: "TP - <name>.docx" (technical), "FP - <name>.docx" (financial),
    "Proposal - <name>.docx" (single document). Only characters Windows forbids in file names are removed."""
    name = str(tender.get("title") or (plan.get("brief") or {}).get("project_name") or "Proposal")
    stem = f"{FILE_TAGS.get(document_id, 'Proposal')} - {name}"
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" .")[:150].rstrip(" .")
    return stem + ".docx"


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
    package = store.read("rfp_package.json") or {}
    tender = package.get("tender") or {}
    checks = run_checks(workspace, knowledge, cfg=cfg)
    blocking = [i for i in checks["issues"] if i["severity"] == "blocking"]
    if blocking and cfg["export"].get("require_clean") and not override_reason.strip():
        raise ExportBlocked(blocking)

    brand = branding()
    company = _company_name(knowledge, brand)
    tidy = Tidy(package, plan, company) if package.get("requirements") is not None else None
    formats = formats or cfg["export"]["formats"]
    all_plan_sections = list(store.sections(plan))
    store.output.mkdir(parents=True, exist_ok=True)

    def _export_one_doc(doc: Dict[str, Any]) -> tuple[List[Dict[str, Any]], Dict[str, Any], List[str]]:
        sections = [s for s in all_plan_sections if s.get("document") == doc["id"]]
        if not sections:
            return [], {}, []
        # the same clean-up as at writing time, so hand-edited text and older drafts follow the same rules
        sections = [{**s, "markdown": tidy.section(clean(s.get("markdown") or ""))}
                    if s.get("kind") == "written" and tidy else s for s in sections]
        doc_versions = {s["id"]: s.get("version") for s in sections}
        annex = _annexures(knowledge, sections) if cfg["export"]["include_annexure_list"] and doc["id"] != "financial" else []
        name = proposal_file_name(doc["id"], tender, plan)
        target = store.output / name
        layout = {k: v for k, v in (cfg["templates"].get(doc["id"]) or {}).items() if k != "sections"}
        render_docx(target, doc["title"], plan, sections, company, annex, brand, document_id=doc["id"], tender=tender,
                    layout=layout, assets=store.dir)
        doc_files = [{"document": doc["id"], "format": "docx", "file": name,
                      "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "size_bytes": target.stat().st_size}]
        doc_warnings: List[str] = []
        if "pdf" in formats:
            pdf = _to_pdf(target)
            if pdf:
                doc_files.append({"document": doc["id"], "format": "pdf", "file": pdf.name,
                                  "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(), "size_bytes": pdf.stat().st_size})
            else:
                doc_warnings.append("PDF skipped: LibreOffice (soffice) is not installed.")
        return doc_files, doc_versions, doc_warnings

    docs = list(plan["documents"])
    if len(docs) > 1:
        with ThreadPoolExecutor(max_workers=min(len(docs), 4)) as pool:
            doc_results = list(pool.map(_export_one_doc, docs))
    else:
        doc_results = [_export_one_doc(doc) for doc in docs]

    files, versions, warnings = [], {}, []
    for doc_files, doc_versions, doc_warnings in doc_results:
        files.extend(doc_files)
        versions.update(doc_versions)
        warnings.extend(doc_warnings)
    manifest = {"exported_at": now_iso(), "actor": actor or None, "files": files, "section_versions": versions,
                "override_reason": override_reason.strip() or None, "blocking_open": len(blocking),
                "knowledge_build": knowledge.manifest["signature"] if knowledge else None, "warnings": sorted(set(warnings))}
    _remove_superseded(store.output, {f["file"] for f in files})
    (store.output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def _remove_superseded(output: Path, current: set) -> None:
    """One file per proposal volume: files an earlier export wrote (listed in its manifest, or the older fixed names)
    are removed when this export names them differently, so the output folder holds only the current proposals."""
    previous = (json.loads((output / "manifest.json").read_text(encoding="utf-8")).get("files") or []
                if (output / "manifest.json").is_file() else [])
    legacy = [f"{stem}.{ext}" for stem in ("Technical_Proposal", "Financial_Proposal", "Proposal") for ext in ("docx", "pdf")]
    for name in {str(f.get("file") or "") for f in previous} | set(legacy):
        if name and name not in current and (output / name).is_file() and Path(name).name == name:
            try:
                (output / name).unlink()
            except OSError:  # open in Word: leave it; the manifest lists only the current files
                pass
