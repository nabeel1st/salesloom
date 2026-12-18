"""Pure Verbatim Document Reader for Module 1 (`engines/qualifier/core/doc_reader.py`).

Replaces legacy Docling and regex extraction conventions with:
  - PDF: Zero-miss 5-signal PyMuPDF triage (`fitz`) + `qwen/qwen3.6-27b` Vision OCR on scanned/complex pages only
  - DOCX: Exact XML body reading order via `python-docx`
  - XLSX: Multi-sheet Markdown tables via `openpyxl`
  - MD / TXT: Direct UTF-8 passthrough
  - SHA-256 Stage-1 read-through caching and verbatim Doc 2 Ground Truth finalization
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from engines.qualifier.core.archive_unpacker import (
    IMAGE_DOC_EXTS,
    unpack_and_collect_documents,
)
from server.core.schemas import (
    ExtractedFigures,
    ExtractedSection,
    ExtractedTable,
    ParsedDocument,
)
from server.llm.groq_client import DEFAULT_VISION_MODEL, GroqClient, resolve_groq_model
from server.shared.io import load_yaml_safe, read_json_safe
from server.shared.telemetry import StageProfiler

logger = logging.getLogger(__name__)

_VISION_SYSTEM_PROMPT = (
    "You are a high-precision document OCR & layout transcriber. "
    "Transcribe every visible heading, paragraph, date, reference number, stamp, handwritten field, "
    "and table cell faithfully into clean Markdown.\n"
    "RULES:\n"
    "1. Preserve every number, date (DD/MM/YYYY), Tender/Ref No., mark/score, currency figure, and party name verbatim.\n"
    "2. Format tables strictly as valid GitHub-Flavored Markdown tables (`| col | ... |`). Merge wrapped headers cleanly.\n"
    "3. Output ONLY the transcribed Markdown starting each page strictly with `### [Page N]` on its own line. "
    "Do NOT summarize, skip rows, alter figures, or invent missing text."
)

_GARBLE_TOKEN_RE = re.compile(
    r"(?:"
    r"[^\x00-\x7F]"
    r"|[A-Za-z][\]\[{}<>\\|*~^`][A-Za-z]"
    r"|[A-Za-z]+\d+[A-Za-z]+"
    r"|\b[bcdfghjklmnpqrstvwxz]{4,}\b"
    r")"
)
_CID_OR_REPL_RE = re.compile(r"\ufffd|cid:\d+", re.IGNORECASE)
_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|"
    r"\d{1,2}-[A-Za-z]{3}-\d{4}|"
    r"(?!24/7/)\d{1,2}/\d{1,2}/\d{2,4}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}|"
    r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}|"
    r"Q[1-4]\s+20\d{2})\b",
    re.IGNORECASE,
)
_METRIC_RE = re.compile(
    r"(?:(?:\$|PKR\.?|Rs\.?|USD|EUR|GBP)\s*[\d,]+(?:\.\d+)?(?:\s*(?:Million|Billion|Lac|Lakh|Crore|[MBK]))?|"
    r"[\d,]+(?:\.\d+)?\s*(?:PKR|USD|EUR|GBP|Million|Billion|Crore|Lac)|"
    r"\b\d+(?:\.\d+)?%|"
    r"\b\d+\s+(?:months?|days?|weeks?|years?|hours?)\b)",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


@dataclass
class PageTriageResult:
    page_no: int
    clean_chars: int
    image_area_ratio: float
    drawings_count: int
    garble_ratio: float
    vision_reasons: List[str] = field(default_factory=list)
    digital_markdown: str = ""
    digital_tables: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class ParsedChunk:
    """Single citation-preserving Markdown chunk for workspace chat and search."""

    chunk_id: str
    source_file: str
    section_path: str
    page_or_row: str
    text: str


def compute_file_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def make_doc_id(file_path: Path, sha256_hex: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", file_path.stem.lower()).strip("_") or "document"
    return f"{slug[:48]}_{sha256_hex[:10]}"


def stage1_config_sig(vision_cfg: Dict[str, Any]) -> str:
    sig_obj = {
        "v": "pure_vlm_v2",
        "mode": str(vision_cfg.get("mode", "smart_hybrid")).lower(),
        "model": str(vision_cfg.get("model", DEFAULT_VISION_MODEL)),
        "dpi": int(vision_cfg.get("dpi", 180)),
        "max_vlm_pages": int(vision_cfg.get("max_vlm_pages_per_pdf", 25) or 0),
    }
    return hashlib.sha256(json.dumps(sig_obj, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def extract_key_figures(text: str, enabled: bool = True) -> ExtractedFigures:
    if not enabled or not text:
        return ExtractedFigures()

    def _dedup(items: List[str]) -> List[str]:
        seen: set[str] = set()
        out: List[str] = []
        for it in items:
            val = re.sub(r"\s+", " ", it).strip()
            if val and val not in seen:
                seen.add(val)
                out.append(val)
        return out

    return ExtractedFigures(
        dates=_dedup(_DATE_RE.findall(text))[:40],
        monetary_and_metrics=_dedup(_METRIC_RE.findall(text))[:50],
        contacts=_dedup(_EMAIL_RE.findall(text))[:20],
    )


def _md_cell(val: Any, max_len: int = 240) -> str:
    txt = re.sub(r"\s+", " ", str(val or "")).strip().replace("|", "\\|")
    if max_len > 0 and len(txt) > max_len:
        return txt[: max_len - 3].rstrip() + "..."
    return txt or "—"


def _table_rows_to_markdown(rows: List[List[Any]]) -> Tuple[str, List[str], List[List[str]]]:
    cleaned: List[List[str]] = []
    for row in rows or []:
        cells = [re.sub(r"\s+", " ", str(c or "")).strip().replace("|", "\\|") for c in row]
        if any(cells):
            cleaned.append(cells)
    if not cleaned:
        return "", [], []
    col_count = max(len(r) for r in cleaned)
    norm_rows = [r + [""] * (col_count - len(r)) for r in cleaned]
    headers = norm_rows[0]
    body_rows = norm_rows[1:]
    header_line = "| " + " | ".join(headers) + " |"
    sep_line = "| " + " | ".join("---" for _ in range(col_count)) + " |"
    body_lines = ["| " + " | ".join(r) + " |" for r in body_rows]
    return "\n".join([header_line, sep_line, *body_lines]), headers, body_rows


def _compute_garble_ratio(text: str) -> float:
    if not text:
        return 0.0
    if _CID_OR_REPL_RE.search(text):
        return 1.0
    tokens = re.findall(r"\S+", text)
    if len(tokens) < 4:
        return 0.0
    weird = sum(1 for tok in tokens if _GARBLE_TOKEN_RE.search(tok))
    return round(weird / max(len(tokens), 1), 4)


def _extract_digital_pdf_page(page: Any, page_no: int) -> Tuple[str, List[Dict[str, Any]], str]:
    tables_info: List[Dict[str, Any]] = []
    table_rects: List[Any] = []
    table_blocks: List[str] = []
    try:
        tf = page.find_tables()
        for tbl in getattr(tf, "tables", None) or []:
            rows = tbl.extract() or []
            md, headers, body = _table_rows_to_markdown(rows)
            if md:
                table_rects.append(tbl.bbox)
                tables_info.append(
                    {"citation": f"Page {page_no}", "markdown": md, "headers": headers, "rows": body, "row_count": len(rows)}
                )
                table_blocks.append(md)
    except Exception:
        pass

    blocks = page.get_text("blocks", sort=True) or []
    text_lines: List[str] = []
    for blk in blocks:
        if len(blk) < 5:
            continue
        x0, y0, x1, y1, txt = blk[0], blk[1], blk[2], blk[3], str(blk[4] or "").strip()
        if not txt:
            continue
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        if any(tx0 <= cx <= tx1 and ty0 <= cy <= ty1 for (tx0, ty0, tx1, ty1) in table_rects):
            continue
        text_lines.append(txt)

    combined = "\n\n".join(text_lines + table_blocks).strip()
    raw_plain = (page.get_text("text") or "").strip()
    return combined, tables_info, raw_plain


def classify_pdf_pages(file_path: Path, vision_cfg: Dict[str, Any]) -> List[PageTriageResult]:
    """Runs the 5-signal Zero-Miss check on every PDF page using PyMuPDF."""
    import fitz

    mode = str(vision_cfg.get("mode") or "smart_hybrid").strip().lower()
    sparse_thresh = int(vision_cfg.get("sparse_chars_threshold", 120))
    img_area_thresh = float(vision_cfg.get("image_area_trigger_ratio", 0.12))
    garble_thresh = float(vision_cfg.get("garble_ratio_threshold", 0.10))
    drawings_thresh = int(vision_cfg.get("vector_drawings_threshold", 40))

    doc = fitz.open(str(file_path))
    results: List[PageTriageResult] = []
    try:
        for idx, page in enumerate(doc, start=1):
            digital_md, digital_tbls, raw_plain = _extract_digital_pdf_page(page, idx)
            clean_chars = len(re.sub(r"\s+", "", raw_plain))
            page_area = max(float(page.rect.width * page.rect.height), 1.0)

            img_area = 0.0
            try:
                for info in page.get_image_info(xrefs=False) or []:
                    bbox = info.get("bbox")
                    if not bbox or len(bbox) < 4:
                        continue
                    w = max(0.0, float(bbox[2]) - float(bbox[0]))
                    h = max(0.0, float(bbox[3]) - float(bbox[1]))
                    if w * h >= 8000.0:
                        img_area += w * h
            except Exception:
                pass
            img_ratio = min(1.0, round(img_area / page_area, 4))

            drawings_count = 0
            try:
                drawings_count = len(page.get_drawings() or [])
            except Exception:
                pass

            garble_ratio = _compute_garble_ratio(raw_plain)
            reasons: List[str] = []
            if mode == "always_vision":
                reasons.append("always_vision")
            else:
                if clean_chars < sparse_thresh:
                    reasons.append(f"sparse_text({clean_chars})")
                if img_ratio >= img_area_thresh:
                    reasons.append(f"raster_image({int(img_ratio * 100)}%)")
                if garble_ratio > garble_thresh:
                    reasons.append(f"garbled_cmap({garble_ratio:.2f})")
                if drawings_count >= drawings_thresh and len(digital_tbls) == 0:
                    reasons.append(f"vector_grid({drawings_count})")

            results.append(
                PageTriageResult(
                    page_no=idx,
                    clean_chars=clean_chars,
                    image_area_ratio=img_ratio,
                    drawings_count=drawings_count,
                    garble_ratio=garble_ratio,
                    vision_reasons=reasons,
                    digital_markdown=digital_md,
                    digital_tables=digital_tbls,
                )
            )
    finally:
        doc.close()
    return results


def _split_vlm_batch_by_page(batch_text: str, page_nums: List[int]) -> Dict[int, str]:
    if not batch_text.strip():
        return {}
    if len(page_nums) == 1:
        cleaned = re.sub(r"^###\s*\[Page\s*\d+\]\s*", "", batch_text.strip(), flags=re.I)
        return {page_nums[0]: cleaned.strip()}

    out: Dict[int, str] = {}
    matches = list(re.finditer(r"(?im)^#{1,4}\s*\[?\s*Page\s+(\d+)\s*\]?", batch_text))
    if not matches:
        out[page_nums[0]] = batch_text.strip()
        return out
    for i, m in enumerate(matches):
        pno = int(m.group(1))
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(batch_text)
        out[pno] = batch_text[start:end].strip()
    return out


def _extract_tables_from_md(page_md: str, citation: str, start_idx: int) -> List[ExtractedTable]:
    tables: List[ExtractedTable] = []
    lines = page_md.splitlines()
    buf: List[str] = []

    def _flush() -> None:
        nonlocal start_idx
        pipe_rows = [ln.strip() for ln in buf if ln.strip().startswith("|")]
        if len(pipe_rows) >= 2:
            parsed_rows = [[c.strip() for c in r.strip("|").split("|")] for r in pipe_rows]
            md = "\n".join(pipe_rows)
            headers = parsed_rows[0] if parsed_rows else []
            data_rows = [r for r in parsed_rows[1:] if not all(set(c.replace("-", "").replace(":", "").strip()) == set() for c in r)]
            tables.append(
                ExtractedTable(
                    table_id=f"tbl_{start_idx:03d}",
                    citation=citation,
                    parent_section=citation,
                    headers=headers,
                    rows=data_rows,
                    row_count=len(data_rows),
                    markdown=md,
                )
            )
            start_idx += 1
        buf.clear()

    for ln in lines:
        if ln.strip().startswith("|"):
            buf.append(ln)
        elif buf:
            _flush()
    _flush()
    return tables


def _read_pdf_verbatim(
    file_path: Path,
    *,
    root_dir: Path,
    doc_id: str,
    cache_root: Path,
    vision_cfg: Dict[str, Any],
    groq_client: Optional[GroqClient] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[str, int, List[ExtractedSection], List[ExtractedTable], List[str], Dict[str, Any]]:
    import fitz

    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Job stopped by user.")

    sig = stage1_config_sig(vision_cfg)
    cache_dir = cache_root / doc_id
    bundle_file = cache_dir / "stage1_bundle.json"
    if bundle_file.is_file():
        cached = read_json_safe(bundle_file, default={})
        if isinstance(cached, dict) and cached.get("config_sig") == sig and cached.get("markdown"):
            tables = [ExtractedTable.model_validate(t) for t in (cached.get("tables") or [])]
            sections = [ExtractedSection.model_validate(s) for s in (cached.get("sections") or [])]
            return (
                str(cached["markdown"]),
                int(cached.get("page_count") or 1),
                sections,
                tables,
                list(cached.get("warnings") or []),
                dict(cached.get("summary") or {}),
            )

    triage = classify_pdf_pages(file_path, vision_cfg)
    flagged_all = [t for t in triage if t.vision_reasons]
    max_vlm = int(vision_cfg.get("max_vlm_pages_per_pdf", 25) or 0)
    warnings: List[str] = []

    if max_vlm > 0 and len(flagged_all) > max_vlm:
        kw = re.compile(r"\b(eligib|mandat|evaluat|marks|score|turnover|warranty|security|scope|deliver|indemn|boq)\b", re.I)
        priority = [t for t in flagged_all if t.page_no <= 5 or kw.search(t.digital_markdown)]
        rest = [t for t in flagged_all if t not in priority]
        selected_set = {t.page_no for t in (priority + rest)[:max_vlm]}
        flagged = [t for t in flagged_all if t.page_no in selected_set]
        warnings.append(f"vlm_budget_cap: Flagged {len(flagged_all)} scanned pages; processed {len(flagged)} priority pages (cap={max_vlm}).")
    else:
        flagged = flagged_all

    page_md_map: Dict[int, str] = {}
    extracted_tables: List[ExtractedTable] = []
    for t in triage:
        page_md_map[t.page_no] = t.digital_markdown
        if not t.vision_reasons:
            for raw_tbl in t.digital_tables:
                extracted_tables.append(
                    ExtractedTable(
                        table_id=f"tbl_{len(extracted_tables) + 1:03d}_p{t.page_no}",
                        citation=raw_tbl["citation"],
                        parent_section=raw_tbl["citation"],
                        headers=raw_tbl.get("headers") or [],
                        rows=raw_tbl.get("rows") or [],
                        row_count=int(raw_tbl.get("row_count") or 0),
                        markdown=raw_tbl["markdown"],
                    )
                )

    vlm_tokens = 0
    vlm_pages_done = 0
    vision_enabled = bool(vision_cfg.get("enabled", True))
    vlm_model = str(vision_cfg.get("model") or resolve_groq_model(root_dir, "vision_reader", DEFAULT_VISION_MODEL)).strip()
    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST")) and groq_client is None and not bool(vision_cfg.get("force_in_tests", False))

    if flagged and vision_enabled and not in_pytest:
        client = groq_client or GroqClient(root_dir, model=vlm_model)
        if client.is_configured():
            dpi = int(vision_cfg.get("dpi", 180))
            batch_sz = max(1, min(3, int(vision_cfg.get("max_images_per_request", 3))))
            page_images: List[Tuple[int, bytes]] = []
            pdf_doc = fitz.open(str(file_path))
            try:
                mat = fitz.Matrix(dpi / 72.0, dpi / 72.0)
                for t in flagged:
                    if cancel_event is not None and cancel_event.is_set():
                        raise InterruptedError("Job stopped by user.")
                    pix = pdf_doc[t.page_no - 1].get_pixmap(matrix=mat, alpha=False)
                    page_images.append((t.page_no, pix.tobytes("png")))
            finally:
                pdf_doc.close()

            vlm_res = client.complete_vision_pages(
                page_images=page_images,
                system_prompt=_VISION_SYSTEM_PROMPT,
                user_prompt_prefix=f"Document: {file_path.name}",
                model=vlm_model,
                max_images_per_request=batch_sz,
                temperature=0.0,
                max_tokens=int(vision_cfg.get("max_output_tokens", 4096)),
            )
            vlm_tokens = int(vlm_res.get("total_tokens") or 0)
            vlm_pages: Dict[int, str] = {}
            for b in vlm_res.get("batches") or []:
                vlm_pages.update(_split_vlm_batch_by_page(str(b.get("text") or ""), list(b.get("pages") or [])))

            for t in flagged:
                clean_md = (vlm_pages.get(t.page_no) or "").strip() or t.digital_markdown
                page_md_map[t.page_no] = clean_md
                if clean_md:
                    vlm_pages_done += 1
                extracted_tables.extend(_extract_tables_from_md(clean_md, f"Page {t.page_no}", len(extracted_tables) + 1))
        else:
            warnings.append(f"Vision OCR skipped for scanned page(s) {[t.page_no for t in flagged]}: GROQ_API_KEY not configured.")
    elif flagged:
        warnings.append(f"Scanned/image page(s) {[t.page_no for t in flagged]} awaiting Vision OCR.")

    parts: List[str] = [f"# Source Document: {file_path.name}", ""]
    sections: List[ExtractedSection] = []
    for t in triage:
        body = (page_md_map.get(t.page_no) or "").strip()
        parts.append(f"### [Page {t.page_no}]")
        if body:
            parts.append(body)
        parts.append("")
        sections.append(ExtractedSection(section_id=f"P{t.page_no:03d}", title=f"Page {t.page_no}", level=3, citation=f"Page {t.page_no}"))

    raw_md = "\n".join(parts).strip() + "\n"
    digital_count = sum(1 for t in triage if not t.vision_reasons)
    summary = {
        "ocr_strategy_used": "pymupdf_plus_qwen_vision" if vlm_pages_done else "pymupdf_digital",
        "digital_pages": digital_count,
        "vlm_pages": vlm_pages_done,
        "vlm_tokens": vlm_tokens,
    }

    cache_dir.mkdir(parents=True, exist_ok=True)
    bundle_file.write_text(
        json.dumps(
            {
                "config_sig": sig,
                "doc_id": doc_id,
                "page_count": len(triage),
                "markdown": raw_md,
                "sections": [s.model_dump() for s in sections],
                "tables": [tb.model_dump() for tb in extracted_tables],
                "warnings": warnings,
                "summary": summary,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return raw_md, max(len(triage), 1), sections, extracted_tables, warnings, summary


def _read_docx_verbatim(file_path: Path) -> Tuple[str, int, List[ExtractedSection], List[ExtractedTable], List[str]]:
    import docx
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = docx.Document(str(file_path))
    parts: List[str] = [f"# Source Document: {file_path.name}", ""]
    sections: List[ExtractedSection] = []
    tables: List[ExtractedTable] = []
    current_sec = "Document Body"

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            p = Paragraph(child, doc)
            text = p.text.strip()
            if not text:
                continue
            style_name = (p.style.name if p.style else "").lower()
            m_h = re.match(r"heading\s*(\d)", style_name)
            if m_h:
                lvl = min(6, max(1, int(m_h.group(1))))
                parts.append(f"{'#' * lvl} {text}")
                current_sec = text
                sections.append(
                    ExtractedSection(section_id=f"SEC-{len(sections) + 1:02d}", title=text, level=lvl, citation=file_path.name)
                )
            else:
                parts.append(text)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            raw_rows = [[c.text for c in r.cells] for r in tbl.rows]
            md, headers, body = _table_rows_to_markdown(raw_rows)
            if md:
                parts.append(md)
                tables.append(
                    ExtractedTable(
                        table_id=f"tbl_{len(tables) + 1:03d}",
                        parent_section=current_sec,
                        citation=f"{file_path.name} ({current_sec})",
                        headers=headers,
                        rows=body,
                        row_count=len(body),
                        markdown=md,
                    )
                )
    raw_md = "\n\n".join(p for p in parts if p).strip() + "\n"
    return raw_md, max(1, len(sections) or 1), sections, tables, []


def _read_xlsx_verbatim(file_path: Path) -> Tuple[str, int, List[ExtractedSection], List[ExtractedTable], List[str]]:
    import openpyxl

    wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
    parts: List[str] = [f"# Source Document: {file_path.name}", ""]
    sections: List[ExtractedSection] = []
    tables: List[ExtractedTable] = []
    try:
        for s_idx, sheet_name in enumerate(wb.sheetnames, start=1):
            ws = wb[sheet_name]
            rows = [[str(cell if cell is not None else "") for cell in row] for row in ws.iter_rows(values_only=True)]
            md, headers, body = _table_rows_to_markdown(rows)
            parts.append(f"### [Sheet: {sheet_name}]")
            sections.append(ExtractedSection(section_id=f"SH-{s_idx:02d}", title=sheet_name, level=3, citation=f"Sheet: {sheet_name}"))
            if md:
                parts.append(md)
                tables.append(
                    ExtractedTable(
                        table_id=f"tbl_{len(tables) + 1:03d}",
                        parent_section=sheet_name,
                        citation=f"Sheet: {sheet_name}",
                        headers=headers,
                        rows=body,
                        row_count=len(body),
                        markdown=md,
                    )
                )
            parts.append("")
    finally:
        wb.close()
    raw_md = "\n".join(parts).strip() + "\n"
    return raw_md, max(1, len(sections)), sections, tables, []


def _read_text_verbatim(file_path: Path) -> Tuple[str, int, List[ExtractedSection], List[ExtractedTable], List[str]]:
    raw = file_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").strip()
    sections: List[ExtractedSection] = []
    for ln in raw.splitlines():
        m = re.match(r"^(#{1,6})\s+(.+)$", ln.strip())
        if m:
            sections.append(
                ExtractedSection(
                    section_id=f"SEC-{len(sections) + 1:02d}",
                    title=m.group(2).strip(),
                    level=len(m.group(1)),
                    citation=file_path.name,
                )
            )
    tables = _extract_tables_from_md(raw, file_path.name, 1)
    body = f"# Source Document: {file_path.name}\n\n{raw}\n"
    return body, 1, sections, tables, []


def _read_csv_verbatim(file_path: Path) -> Tuple[str, int, List[ExtractedSection], List[ExtractedTable], List[str]]:
    import csv

    raw = file_path.read_text(encoding="utf-8", errors="replace")
    rows = list(csv.reader(raw.splitlines()))
    md, headers, body = _table_rows_to_markdown(rows)
    sec_title = f"CSV Table ({file_path.name})"
    sections = [ExtractedSection(section_id="CSV-01", title=sec_title, level=3, citation=file_path.name)]
    tables: List[ExtractedTable] = []
    if md:
        tables.append(
            ExtractedTable(
                table_id="tbl_001",
                parent_section=sec_title,
                citation=file_path.name,
                headers=headers,
                rows=body,
                row_count=len(body),
                markdown=md,
            )
        )
    out = f"# Source Document: {file_path.name}\n\n### [Sheet: {file_path.stem}]\n{md or raw}\n"
    return out, 1, sections, tables, []


def _read_image_verbatim(
    file_path: Path,
    *,
    root_dir: Path,
    vision_cfg: Dict[str, Any],
    groq_client: Optional[GroqClient] = None,
) -> Tuple[str, int, List[ExtractedSection], List[ExtractedTable], List[str]]:
    warnings: List[str] = []
    client = _get_vision_client(root_dir, groq_client, vision_cfg)
    vlm_model = str(vision_cfg.get("model") or DEFAULT_VISION_MODEL)
    md_body = ""
    if client is not None and client.is_configured():
        try:
            img_bytes = file_path.read_bytes()
            vlm_res = client.complete_vision_pages(
                page_images=[(1, img_bytes)],
                system_prompt=_VISION_SYSTEM_PROMPT,
                user_prompt_prefix=f"Image attachment: {file_path.name}",
                model=vlm_model,
                max_images_per_request=1,
                temperature=0.0,
                max_tokens=int(vision_cfg.get("max_output_tokens", 4096)),
            )
            batches = vlm_res.get("batches") or []
            if batches:
                raw_txt = str(batches[0].get("text") or "").strip()
                md_body = re.sub(r"^###\s*\[Page\s+1\]\s*", "", raw_txt, flags=re.I).strip()
        except Exception as exc:
            warnings.append(f"[{file_path.name}] Vision OCR failed: {exc}")
    else:
        warnings.append(f"[{file_path.name}] Scanned image attachment awaiting Vision OCR (GROQ_API_KEY not configured).")

    sections = [ExtractedSection(section_id="IMG-01", title=f"Image {file_path.name}", level=3, citation=file_path.name)]
    tables = _extract_tables_from_md(md_body, file_path.name, 1) if md_body else []
    full_md = f"# Source Document: {file_path.name}\n\n### [Page 1]\n{md_body or f'[Scanned image attachment: {file_path.name}]'}\n"
    return full_md, 1, sections, tables, warnings


def chunk_markdown(
    md_text: str,
    *,
    source_file: str,
    stem: str = "doc",
    max_chunk_chars: int = 1800,
) -> List[ParsedChunk]:
    """Splits clean extracted Markdown cleanly along page/heading boundaries without breaking tables."""
    sections = re.split(r"(?m)(?=^###\s+\[(?:Page|Sheet:|Document:)|^#{1,3}\s+)", md_text or "")
    chunks: List[ParsedChunk] = []
    current_page = "Doc"
    for sec in sections:
        block = sec.strip()
        if not block:
            continue
        first_line = block.splitlines()[0].lstrip("#").strip()
        m_loc = re.match(r"^\[(Page\s+\d+|Sheet:\s*[^\]]+|Document[^\]]*)\]$", first_line, re.I)
        if m_loc:
            current_page = m_loc.group(1).strip()
            if len(block.splitlines()) <= 1:
                continue
        for start in range(0, len(block), max(400, max_chunk_chars)):
            piece = block[start : start + max_chunk_chars].strip()
            if piece:
                chunks.append(
                    ParsedChunk(
                        chunk_id=f"{stem}_{len(chunks) + 1:04d}",
                        source_file=source_file,
                        section_path=first_line[:100] or "Document",
                        page_or_row=current_page[:40],
                        text=piece,
                    )
                )
    return chunks


class DocReader:
    """Stateless Module 1 verbatim reader & Ground Truth (Doc 2) locker inside `engines/qualifier/`."""

    CACHE_SUBDIR = ".reader_cache"

    def __init__(
        self,
        root_dir: Path | str,
        *,
        parser_fn: Optional[Callable[[Path], ParsedDocument]] = None,
        groq_client: Optional[GroqClient] = None,
    ) -> None:
        self.root_dir = Path(root_dir).resolve()
        self._parser_fn = parser_fn
        self._groq_client = groq_client
        q_cfg = load_yaml_safe(self.root_dir / "engines" / "qualifier" / "config" / "settings.yaml")
        self.vision_cfg: Dict[str, Any] = dict(q_cfg.get("vision_ocr") or {})
        rel_cache = str((q_cfg.get("doc_reader") or {}).get("cache_dir") or "engines/qualifier/data/.cache")
        self.shared_cache_dir = (self.root_dir / rel_cache).resolve()

    def parse_single(
        self,
        file_path: Path,
        *,
        cancel_event: Optional[threading.Event] = None,
    ) -> ParsedDocument:
        if not file_path.exists():
            raise FileNotFoundError(f"Document not found: {file_path}")
        if self._parser_fn is not None:
            return self._parser_fn(file_path)

        ext = file_path.suffix.lower()
        sha = compute_file_sha256(file_path)
        doc_id = make_doc_id(file_path, sha)
        summary: Dict[str, Any] = {}

        if ext == ".pdf":
            raw_md, pages, sections, tables, warnings, summary = _read_pdf_verbatim(
                file_path,
                root_dir=self.root_dir,
                doc_id=doc_id,
                cache_root=self.shared_cache_dir,
                vision_cfg=self.vision_cfg,
                groq_client=self._groq_client,
                cancel_event=cancel_event,
            )
        elif ext == ".docx":
            raw_md, pages, sections, tables, warnings = _read_docx_verbatim(file_path)
        elif ext == ".xlsx":
            raw_md, pages, sections, tables, warnings = _read_xlsx_verbatim(file_path)
        elif ext == ".csv":
            raw_md, pages, sections, tables, warnings = _read_csv_verbatim(file_path)
        elif ext in IMAGE_DOC_EXTS:
            raw_md, pages, sections, tables, warnings = _read_image_verbatim(
                file_path,
                root_dir=self.root_dir,
                vision_cfg=self.vision_cfg,
                groq_client=self._groq_client,
            )
        elif ext in {".md", ".txt"}:
            raw_md, pages, sections, tables, warnings = _read_text_verbatim(file_path)
        else:
            raise ValueError(f"Unsupported solicitation file extension '{ext}'.")

        figs = extract_key_figures(raw_md)
        words = len(re.findall(r"\S+", raw_md))
        return ParsedDocument(
            source_filename=file_path.name,
            file_type=ext.lstrip("."),
            page_or_sheet_count=max(1, pages),
            word_count=words,
            extracted_figures=figs,
            markdown_text=raw_md,
            sections=sections,
            tables=tables,
            warnings=warnings,
            extraction_telemetry=summary,
        )

    def chunk_document(self, file_path: Path, source_label: Optional[str] = None) -> List[ParsedChunk]:
        """Reads any supported KB document cleanly into citation-preserving Markdown chunks."""
        parsed = self.parse_single(file_path)
        return chunk_markdown(parsed.markdown_text, source_file=source_label or file_path.name)

    def read_to_workspace_cache(
        self,
        file_paths: List[Path],
        *,
        workspace_dir: Path,
        rfp_id: Optional[str] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> ParsedDocument:
        """Extracts lossless raw solicitation content into `evidence/.reader_cache/` without finalizing Doc 2 yet."""
        clean_paths = [p for p in file_paths if p.exists()]
        if not clean_paths:
            raise FileNotFoundError("No valid RFP documents provided.")

        ws_id = rfp_id or workspace_dir.name
        profiler = StageProfiler(self.root_dir, "intake_reader", rfp_id=ws_id)
        unpack_root = workspace_dir / "evidence" / self.CACHE_SUBDIR / "unpacked"
        unpack_res = unpack_and_collect_documents(clean_paths, extract_root=unpack_root)
        target_paths = unpack_res.files if unpack_res.files else clean_paths

        with profiler.phase("verbatim_read", category="extraction", metadata={"file_count": len(target_paths), "unpacked_archives": len(unpack_res.unpacked_archives)}):
            if len(target_paths) == 1 and not unpack_res.warnings:
                parsed_doc = self.parse_single(target_paths[0], cancel_event=cancel_event)
                if unpack_res.unpacked_archives:
                    parsed_doc.warnings.append(
                        f"Unpacked archive(s): {', '.join(unpack_res.unpacked_archives)}"
                    )
            else:
                bodies: List[str] = []
                all_secs: List[ExtractedSection] = []
                all_tbls: List[ExtractedTable] = []
                all_warn: List[str] = list(unpack_res.warnings)
                if unpack_res.unpacked_archives:
                    all_warn.insert(0, f"Unpacked archive(s): {', '.join(unpack_res.unpacked_archives)}")
                total_pg = 0
                for idx, p in enumerate(target_paths, start=1):
                    label = unpack_res.display_names.get(p, p.name)
                    single = self.parse_single(p, cancel_event=cancel_event)
                    total_pg += single.page_or_sheet_count
                    all_warn.extend(f"[{label}] {w}" for w in single.warnings)
                    for s in single.sections:
                        all_secs.append(s.model_copy(update={"citation": f"{label} • {s.citation}"}))
                    for t in single.tables:
                        all_tbls.append(t.model_copy(update={"citation": f"{label} • {t.citation}"}))
                    bodies.append(f"## [Document {idx}: {label}]\n\n{single.markdown_text.strip()}")
                combined_md = "\n\n---\n\n".join(bodies).strip() + "\n"
                parsed_doc = ParsedDocument(
                    source_filename=", ".join(unpack_res.display_names.get(p, p.name) for p in target_paths),
                    file_type="bundle" if (len(target_paths) > 1 or unpack_res.unpacked_archives) else target_paths[0].suffix.lstrip("."),
                    page_or_sheet_count=max(1, total_pg),
                    word_count=len(re.findall(r"\S+", combined_md)),
                    extracted_figures=extract_key_figures(combined_md),
                    markdown_text=combined_md,
                    sections=all_secs,
                    tables=all_tbls,
                    warnings=all_warn,
                )

        parsed_doc.extraction_telemetry = profiler.finish(
            {
                "page_or_sheet_count": parsed_doc.page_or_sheet_count,
                "word_count": parsed_doc.word_count,
                "tables_count": len(parsed_doc.tables),
            }
        )

        cache_dir = workspace_dir / "evidence" / self.CACHE_SUBDIR
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / "raw_parsed_rfp.md").write_text(parsed_doc.markdown_text, encoding="utf-8")
        (cache_dir / "raw_parsed_structure.json").write_text(
            parsed_doc.model_dump_json(indent=2, exclude={"markdown_text"}),
            encoding="utf-8",
        )
        return parsed_doc

    @classmethod
    def resolve_cached_markdown_path(cls, workspace_dir: Path) -> Optional[Path]:
        for cand in (
            workspace_dir / "artifacts" / "00_parsed_rfp.md",
            workspace_dir / "evidence" / cls.CACHE_SUBDIR / "raw_parsed_rfp.md",
        ):
            if cand.is_file():
                return cand
        return None

    @classmethod
    def resolve_cached_structure_path(cls, workspace_dir: Path) -> Optional[Path]:
        for cand in (
            workspace_dir / "artifacts" / "00_parsed_structure.json",
            workspace_dir / "evidence" / cls.CACHE_SUBDIR / "raw_parsed_structure.json",
        ):
            if cand.is_file():
                return cand
        return None

    def finalize_ground_truth(
        self,
        workspace_dir: Path,
        *,
        human_remarks: str = "",
        evidence_entries: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[Path, Path]:
        """Locks unaltered Doc 2 (`00_parsed_rfp.md` + compact `00_parsed_structure.json`) on Gate 1 Qualification."""
        artifacts_dir = workspace_dir / "artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        cache_dir = workspace_dir / "evidence" / self.CACHE_SUBDIR

        raw_md_path = cache_dir / "raw_parsed_rfp.md"
        target_md = artifacts_dir / "00_parsed_rfp.md"
        if raw_md_path.is_file():
            verbatim_body = raw_md_path.read_text(encoding="utf-8", errors="replace").strip()
        elif target_md.is_file():
            verbatim_body = target_md.read_text(encoding="utf-8", errors="replace").strip()
        else:
            input_dir = workspace_dir / "input"
            in_files = sorted(p for p in input_dir.iterdir() if p.is_file()) if input_dir.is_dir() else []
            parsed_doc = self.read_to_workspace_cache(in_files, workspace_dir=workspace_dir)
            verbatim_body = parsed_doc.markdown_text.strip()

        # Preserve 100% unaltered client RFP source text; place Gate 1 human clarifications only in a clearly fenced addendum
        addendum_lines: List[str] = []
        clean_remarks = (human_remarks or "").strip()
        ev_rows = [e for e in (evidence_entries or []) if isinstance(e, dict)]
        if clean_remarks or ev_rows:
            addendum_lines.extend(["", "---", "", "## Gate 1 Human Clarifications & Verified Proofs"])
            if clean_remarks:
                addendum_lines.extend(["", "### Bid Team Gate 1 Remarks", clean_remarks])
            if ev_rows:
                addendum_lines.extend(["", "### Attached Gate 1 Evidence Files"])
                for ev in ev_rows:
                    ev_name = ev.get("original_filename") or ev.get("filename") or Path(str(ev.get("file_path") or "file")).name
                    addendum_lines.append(
                        f"- **{ev.get('req_id') or ev.get('requirement_id', 'GEN')}**: `{ev_name}` "
                        f"(submitted by {ev.get('submitter', 'reviewer')}: {ev.get('note', 'attached')})"
                    )

        final_md = verbatim_body + ("\n" + "\n".join(addendum_lines) if addendum_lines else "") + "\n"
        target_md.write_text(final_md, encoding="utf-8")

        raw_struct_path = cache_dir / "raw_parsed_structure.json"
        target_struct = artifacts_dir / "00_parsed_structure.json"
        if raw_struct_path.is_file():
            target_struct.write_text(raw_struct_path.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
        elif not target_struct.is_file():
            target_struct.write_text(
                json.dumps(
                    {
                        "source_filename": workspace_dir.name,
                        "file_type": "markdown",
                        "page_or_sheet_count": 1,
                        "word_count": len(re.findall(r"\S+", final_md)),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        return target_md, target_struct
