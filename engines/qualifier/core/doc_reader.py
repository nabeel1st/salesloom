"""Pure Verbatim Document Reader for Module 1 (`engines/qualifier/core/doc_reader.py`).

  - PDF: code first, Qwen review. PyMuPDF reads every page and its text is kept as the base. Pages it cannot fully
    read (pictures with text, tables, garbled fonts, likely-mandatory pages) get a Qwen review that returns only what is
    missing or wrong; scanned pages are transcribed by Qwen. Parallel, paced by the shared rate limiter, cached per page.
    Settings: `reading` in engines/qualifier/config/settings.yaml; machine profile and models in config.yaml.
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
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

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
from server.llm.groq_client import (DEFAULT_VISION_MODEL, GroqClient, parse_json_object, resolve_groq_model,
                                    strip_think)

ReadingEvent = Callable[[str, Dict[str, Any]], None]
"""`on_event(kind, data)` while a document is read:
  page_read       {document, done, total}            a page Qwen had to read is finished
  priority_ready  {document, markdown, pages, pages_total}   the most relevant pages are read (for a preliminary check)"""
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
    vision_reasons: List[str] = field(default_factory=list)  # why the page needs Qwen (empty: code reads it alone)
    digital_markdown: str = ""
    digital_tables: List[Dict[str, Any]] = field(default_factory=list)
    route: str = "code"            # code | review (code text + Qwen gap check) | transcribe (Qwen reads the whole page)
    score: float = 0.0             # Locate score: how likely the page holds mandatory content (0-1)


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


READING_PROMPT_VERSION = "code_first_review_v2"  # part of the cache key: a prompt change re-reads pages


def reading_settings(root_dir: Path) -> Dict[str, Any]:
    """Page-reading settings: `reading` in the qualifier settings, plus the machine profile's parallelism and the vision
    model from config.yaml."""
    from server.llm.groq_client import llm_settings

    root = Path(root_dir)
    q_cfg = load_yaml_safe(root / "engines" / "qualifier" / "config" / "settings.yaml") or {}
    reading = q_cfg.get("reading") or {}
    routing = reading.get("routing") or {}
    review = reading.get("review") or {}
    merge = reading.get("merge") or {}
    profile = llm_settings(root)
    return {
        "enabled": bool(reading.get("enabled", True)),
        "mode": str(reading.get("mode") or "code_first_review").strip().lower(),
        "review_pages": str(reading.get("review_pages") or "critical").strip().lower(),
        "dpi": int(reading.get("dpi") or 160),
        "model": resolve_groq_model(root, "vision_reader", DEFAULT_VISION_MODEL),
        "max_parallel_calls": int(profile["max_parallel_calls"]),
        "max_render_parallel": int(profile["max_render_parallel"]),
        "scan_workers": int(profile.get("max_scan_workers") or 1),
        "sparse_chars": int(routing.get("sparse_chars", 120)),
        "picture_page_share": float(routing.get("picture_page_share", 0.6)),
        "image_min_page_share": float(routing.get("image_min_page_share", 0.05)),
        "image_repeat_pages": int(routing.get("image_repeat_pages", 3)),
        "tables_to_review": bool(routing.get("tables_to_review", True)),
        "vector_drawings": int(routing.get("vector_drawings", 40)),
        "garble_ratio": float(routing.get("garble_ratio", 0.10)),
        "critical_score": float(routing.get("critical_score", 0.75)),
        "gap_max_output_tokens": int(review.get("gap_max_output_tokens", 1500)),
        "max_output_tokens": int(review.get("transcribe_max_output_tokens", 4096)),
        "second_read_on_doubt": bool(review.get("second_read_on_doubt", True)),
        "confirm_figures_on_critical": bool(review.get("confirm_figures_on_critical", True)),
        "mark_additions": str(merge.get("mark_additions") or "[from page image]"),
        "table_layout_word_match": float(merge.get("table_layout_word_match", 0.98)),
        "on_conflict": str(merge.get("on_conflict") or "review"),
        "force_in_tests": bool(reading.get("force_in_tests", False)),
        "preliminary_after_pages": int((q_cfg.get("verdict") or {}).get("preliminary_after_pages") or 15),
    }

def stage1_config_sig(cfg: Dict[str, Any]) -> str:
    """Cache key of a document's reading: changes when anything that changes the result changes."""
    keys = ("mode", "review_pages", "dpi", "model", "sparse_chars", "picture_page_share", "image_min_page_share",
            "image_repeat_pages", "tables_to_review", "vector_drawings", "garble_ratio", "critical_score",
            "gap_max_output_tokens", "max_output_tokens", "second_read_on_doubt", "confirm_figures_on_critical",
            "mark_additions", "table_layout_word_match", "on_conflict")
    sig_obj = {"v": READING_PROMPT_VERSION, **{k: cfg.get(k) for k in keys}}
    return hashlib.sha256(json.dumps(sig_obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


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


def _extract_digital_pdf_page(page: Any, page_no: int, has_lines: bool = True) -> Tuple[str, List[Dict[str, Any]], str]:
    tables_info: List[Dict[str, Any]] = []
    table_rects: List[Any] = []
    table_blocks: List[str] = []
    try:
        if not has_lines:  # table detection needs drawn lines; skipping it on plain pages saves ~0.2 s per page
            raise LookupError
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
    if table_rects:
        page_words = set(re.findall(r"[a-z0-9]+", raw_plain.lower()))
        kept_words = set(re.findall(r"[a-z0-9]+", combined.lower()))
        if page_words - kept_words:
            # the table extraction lost cell text (merged cells): keep every text block as well, never lose a word
            all_blocks = [str(b[4] or "").strip() for b in blocks if len(b) >= 5 and str(b[4] or "").strip()]
            combined = "\n\n".join(all_blocks + table_blocks).strip()
    return combined, tables_info, raw_plain


_LOCATE_HEADINGS = re.compile(
    r"eligib|qualification criteria|qualifying criteria|mandatory|instructions? to (?:bidders|tenderers)|bid data sheet"
    r"|\bBDS\b|evaluation criteria|evaluation of (?:bids|proposals)|terms and conditions|conditions of contract"
    r"|\bGCC\b|\bSCC\b|disqualif|pre[\s-]?bid|bid security|earnest money|technical (?:requirements|specifications)"
    r"|scope of (?:work|supply)", re.I)
_OBLIGATION_WORDS = re.compile(
    r"\b(?:shall|must|required|mandatory|minimum|not less than|at least|rejected|disqualif\w*|non[\s-]responsive)\b", re.I)
_THRESHOLD_RE = re.compile(r"(?:PKR|Rs\.?|USD|\$)\s*[\d,]+|\b\d+(?:\.\d+)?\s*%|\b\d+\s+(?:years?|months?|projects?)\b", re.I)


def locate_score(text: str, has_table: bool) -> float:
    """How likely a page holds mandatory content (0-1): a relevant heading, obligation words, thresholds, a table.
    Sets the reading order and marks critical pages; it never decides on its own that a page is skipped."""
    score = 0.45 if _LOCATE_HEADINGS.search(text or "") else 0.0
    score += min(0.35, 0.05 * len(_OBLIGATION_WORDS.findall(text or "")))
    score += 0.1 if _THRESHOLD_RE.search(text or "") else 0.0
    score += 0.1 if has_table else 0.0
    return round(min(1.0, score), 2)


def _route_page(cfg: Dict[str, Any], *, clean_chars: int, garble: float, picture_share: float, text_image_share: float,
                has_table: bool, score: float) -> Tuple[str, List[str]]:
    """Code reads every page; this decides whether Qwen also reviews it, or must read it whole."""
    if cfg.get("mode") == "all_vision":
        return "transcribe", ["all_vision"]
    if clean_chars < int(cfg["sparse_chars"]):
        if picture_share <= 0 and not has_table:
            return "code", []  # a near-empty page with nothing visual (divider, title page): code's text is complete
        return "transcribe", [f"sparse_text({clean_chars})"]
    if garble > float(cfg["garble_ratio"]):
        return "transcribe", [f"garbled_text({garble:.2f})"]
    if picture_share >= float(cfg["picture_page_share"]):
        return "transcribe", [f"picture_page({int(picture_share * 100)}%)"]
    reasons: List[str] = []
    if text_image_share > 0:
        reasons.append(f"text_image({int(text_image_share * 100)}%)")
    if has_table and cfg.get("tables_to_review", True):
        reasons.append("table")
    if score >= float(cfg["critical_score"]):
        reasons.append(f"critical({score:.2f})")
    if not reasons and cfg.get("review_pages") == "all_pages":
        reasons.append("all_pages")
    return ("review", reasons) if reasons else ("code", [])


SCAN_PARALLEL_MIN_PAGES = 40  # below this, starting scan processes costs more than it saves


def _image_key(info: Dict[str, Any]) -> Tuple[Any, ...]:
    """Identifies an image across pages by its pixels and encoded size. (Asking PyMuPDF for image xrefs hashes every
    image: 90+ s on a 159-page tender, against 0.25 s for this.)"""
    return info.get("width"), info.get("height"), info.get("colorspace"), info.get("size")


def _repeated_images(doc: Any, cfg: Dict[str, Any]) -> set:
    """Images on `image_repeat_pages`+ pages: logos and letterheads, never page content."""
    from collections import Counter

    image_pages: Counter = Counter()
    for page in doc:
        try:
            image_pages.update({_image_key(i) for i in page.get_image_info() or []})
        except Exception:
            pass
    return {k for k, n in image_pages.items() if n >= int(cfg["image_repeat_pages"])}


def _scan_page(page: Any, idx: int, cfg: Dict[str, Any], repeated: set) -> PageTriageResult:
    """Code reads one page (text, tables, images, fonts) and routes it: code only, Qwen review, or Qwen transcription."""
    try:
        infos = [i for i in (page.get_image_info() or []) if i.get("bbox") and len(i["bbox"]) >= 4]
    except Exception:
        infos = []
    try:
        drawings = page.get_drawings() or []
    except Exception:
        drawings = []
    segments = sum(len(d.get("items") or []) for d in drawings)  # one rectangle path can hold a whole grid
    digital_md, digital_tbls, raw_plain = _extract_digital_pdf_page(page, idx, has_lines=segments >= 4)
    clean_chars = len(re.sub(r"\s+", "", raw_plain))
    page_area = max(float(page.rect.width * page.rect.height), 1.0)
    picture_area = text_image_area = 0.0
    for info in infos:
        if _image_key(info) in repeated:
            continue
        x0, y0, x1, y1 = (float(v) for v in info["bbox"][:4])
        area = max(0.0, x1 - x0) * max(0.0, y1 - y0)
        picture_area += area  # every image counts: some scanners store a page as dozens of thin strips
        if area / page_area >= float(cfg["image_min_page_share"]):
            text_image_area += area
    picture_share = min(1.0, round(picture_area / page_area, 4))
    text_image_share = min(1.0, round(text_image_area / page_area, 4))
    has_table = bool(digital_tbls) or len(drawings) >= int(cfg["vector_drawings"])
    garble = _compute_garble_ratio(raw_plain)
    score = locate_score(raw_plain, has_table)
    route, reasons = _route_page(cfg, clean_chars=clean_chars, garble=garble, picture_share=picture_share,
                                 text_image_share=text_image_share, has_table=has_table, score=score)
    return PageTriageResult(page_no=idx, clean_chars=clean_chars, image_area_ratio=picture_share,
                            drawings_count=len(drawings), garble_ratio=garble, vision_reasons=reasons,
                            digital_markdown=digital_md, digital_tables=digital_tbls, route=route, score=score)


def _scan_pages(path: str, page_nos: List[int], cfg: Dict[str, Any], repeated: List[Any]) -> List[PageTriageResult]:
    """Scans some pages of one PDF (module level, so scan processes can run it); most relevant first."""
    import fitz

    doc = fitz.open(path)
    try:
        keys = {tuple(k) for k in repeated}
        found = [_scan_page(doc[n - 1], n, cfg, keys) for n in page_nos]
    finally:
        doc.close()
    return sorted(found, key=lambda t: (-t.score, t.page_no))


def iter_pdf_pages(file_path: Path, cfg: Dict[str, Any], workers: int = 1) -> Iterator[PageTriageResult]:
    """Every page of a PDF, scanned and routed, yielded as soon as it is ready so the AI reading can start before the
    scan ends. Long documents are scanned in chunks on `workers` processes (most relevant first within a chunk); if
    the processes cannot start, the rest is scanned here."""
    import fitz

    doc = fitz.open(str(file_path))
    try:
        total, repeated = doc.page_count, _repeated_images(doc, cfg)
        if workers <= 1 or total < SCAN_PARALLEL_MIN_PAGES:
            for n in range(1, total + 1):
                yield _scan_page(doc[n - 1], n, cfg, repeated)
            return
    finally:
        doc.close()

    from concurrent.futures import ProcessPoolExecutor, as_completed

    size = max(4, -(-total // (workers * 4)))  # ~4 chunks per process: early pages arrive early, load stays even
    chunks = [list(range(start, min(start + size, total + 1))) for start in range(1, total + 1, size)]
    seen: set = set()
    pool = ProcessPoolExecutor(max_workers=workers)
    try:
        futures = [pool.submit(_scan_pages, str(file_path), chunk, cfg, list(repeated)) for chunk in chunks]
        for fut in as_completed(futures):
            for page in fut.result():
                seen.add(page.page_no)
                yield page
    except Exception:  # BrokenProcessPool and the like: finish in this process
        rest = [n for n in range(1, total + 1) if n not in seen]
        for page in _scan_pages(str(file_path), rest, cfg, list(repeated)):
            yield page
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def classify_pdf_pages(file_path: Path, cfg: Dict[str, Any], workers: int = 1) -> List[PageTriageResult]:
    """Every page of a PDF, scanned and routed, in page order (see iter_pdf_pages)."""
    return sorted(iter_pdf_pages(file_path, cfg, workers), key=lambda t: t.page_no)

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


_REVIEW_SYSTEM_PROMPT = (
    "You check one page of a tender document. You get the page image and the text a PDF library extracted from it. "
    "Report ONLY what that extracted text is missing or got wrong; never rewrite, summarise or translate text that is "
    "already correct.\n"
    "Missing text includes words inside pictures, stamps, scanned inserts and table cells that are absent from the "
    "extracted text. Copy every word, number, date and amount exactly as printed.\n"
    "Ignore logos, letterheads, watermarks, page numbers and running headers or footers: they are not tender content. "
    "Do not report text that is in the extracted text with different line breaks or spacing.\n"
    'Return ONE JSON object: {"complete": true|false, '
    '"missing": [{"after": "<the exact extracted words this text follows, or START or END>", "text": "<the missing text exactly as printed>"}], '
    '"conflicts": [{"extracted": "<the extracted words>", "page": "<what the page actually shows>"}], '
    '"tables": [{"markdown": "<a table on the page as a Markdown table, in the page\'s own words>"}]}.\n'
    'If nothing is missing or wrong, return {"complete": true, "missing": [], "conflicts": [], "tables": []}.'
)
_CONFIRM_SYSTEM_PROMPT = (
    "You check whether a text is printed on a tender page image. Answer ONE JSON object: "
    '{"present": true|false}. Answer true only if the exact text, with the same numbers, is on the page.'
)


# ------------------------------------------------------------------ Qwen page helpers (PDF pages and image files alike)

def qwen_transcribe(client: GroqClient, model: str, image: bytes, label: str, max_tokens: int, *, note: str = "",
                    mime: str = "image/png") -> Tuple[str, Optional[str], int]:
    """Qwen reads a whole page image: (text, doubt or None, tokens)."""
    comp = client.ask(_VISION_SYSTEM_PROMPT, f"{label}. Transcribe it verbatim in clean Markdown.{(' ' + note) if note else ''}",
                      images=[image], image_mime=mime, max_tokens=max_tokens, model=model)
    text = re.sub(r"^\s*#{1,4}\s*\[?\s*Page\s*\d+\s*\]?\s*", "", strip_think(comp.content)).strip()
    return text, _reading_doubt(text, comp.completion_tokens, max_tokens), comp.total_tokens


def qwen_transcribe_checked(client: GroqClient, model: str, render: Callable[[float], bytes], label: str,
                            max_tokens: int, *, second_read: bool = True, mime: str = "image/png",
                            ) -> Tuple[str, Optional[str], int]:
    """A transcription that is cut off, looping or empty is read once more at 1.25x resolution; the better one is kept.
    `render(scale)` returns the page image at that scale."""
    text, doubt, tokens = qwen_transcribe(client, model, render(1.0), label, max_tokens, mime=mime)
    if doubt and second_read:
        text2, doubt2, used = qwen_transcribe(
            client, model, render(1.25), label, max_tokens, mime=mime,
            note=f"An earlier reading was {doubt.replace('_', ' ')}: read it again carefully; write long blank lines as ____.")
        tokens += used
        if not doubt2 or len(_plain_words(text2)) > len(_plain_words(text)):
            text, doubt = text2, doubt2
    return text, doubt, tokens


def qwen_review(client: GroqClient, model: str, image: bytes, label: str, code_text: str, *, want_tables: bool,
                max_tokens: int) -> Tuple[Optional[Dict[str, Any]], int]:
    """Qwen compares a page image with code's text and returns only the gaps (None when its answer is unreadable)."""
    prompt = (f"{label}.\n<extracted_text>\n{code_text}\n</extracted_text>\n"
              + ("Also return each table on the page in `tables`." if want_tables
                 else "Return `tables` as [] (tables are already captured)."))
    comp = client.ask(_REVIEW_SYSTEM_PROMPT, prompt, images=[image], max_tokens=max_tokens, json_mode=True, model=model)
    return (None if comp.cut_off else parse_json_object(comp.content)), comp.total_tokens  # cut off: page needs review


def qwen_confirm(client: GroqClient, model: str, image: bytes, text: str) -> Tuple[bool, int]:
    """A second look: is this exact text (same numbers) printed on the page?"""
    comp = client.ask(_CONFIRM_SYSTEM_PROMPT, f"Text: {text}", images=[image], max_tokens=60, json_mode=True, model=model)
    return bool((parse_json_object(comp.content) or {}).get("present")), comp.total_tokens


def _page_markdown_by_number(markdown: str) -> Dict[int, str]:
    """{page number: text} from a document's "### [Page N]" markdown."""
    pages: Dict[int, str] = {}
    for match in re.finditer(r"(?ms)^### \[Page (\d+)\]\n(.*?)(?=^### \[Page \d+\]|\Z)", markdown or ""):
        pages[int(match.group(1))] = match.group(2).strip()
    return pages


def _plain_words(text: str) -> set:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _norm_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _reading_doubt(text: str, completion_tokens: int, max_tokens: int) -> Optional[str]:
    """Why a Qwen transcription cannot be trusted as it is: cut off, looping, or empty."""
    if not (text or "").strip():
        return "empty"
    if completion_tokens and max_tokens and completion_tokens >= int(max_tokens * 0.97):
        return "cut_off"
    if re.search(r"(.)\1{79,}", text):
        return "repeating_characters"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not re.fullmatch(r"[|:\-\s]+", ln.strip())]
    if lines:
        from collections import Counter

        line, count = Counter(lines).most_common(1)[0]
        if count >= 6 and len(line) > 3:
            return "repeating_lines"
    return None


def _merge_review(code_md: str, review: Dict[str, Any], cfg: Dict[str, Any],
                  confirm: Optional[Callable[[str], bool]]) -> Tuple[str, Dict[str, Any]]:
    """Code's text stays; missing text is added in place with a marker; table layouts are kept only when every word is
    already in code's text; conflicts are recorded, never applied silently."""
    notes: Dict[str, Any] = {"additions": 0, "dropped": 0, "unconfirmed": 0, "conflicts": [], "tables": []}
    marker = cfg.get("mark_additions") or ""
    code_norm = _norm_text(code_md)
    code_words = _plain_words(code_md)
    lines = code_md.splitlines()
    head: List[str] = []
    tail: List[str] = []
    after_line: Dict[int, List[str]] = {}

    for item in review.get("missing") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        words = _plain_words(text)
        if len(_norm_text(text)) < 2:
            continue
        if len(words) < 3 and not re.search(r"\d", text):
            notes["dropped"] += 1  # a fragment ("Note:"), not content
            continue
        if _norm_text(text) in code_norm or (words and len(words & code_words) / len(words) >= 0.8):
            notes["dropped"] += 1  # already in code's text (possibly with other line breaks)
            continue
        if confirm is not None and re.search(r"\d", text) and not confirm(text):
            notes["unconfirmed"] += 1
            continue
        block = (f"{marker}\n{text}" if text.startswith("|") else f"{marker} {text}") if marker else text
        anchor = _norm_text(str(item.get("after") or ""))[:60]
        if anchor == "start":
            head.append(block)
        elif anchor and anchor != "end":
            idx = next((i for i, ln in enumerate(lines) if anchor in _norm_text(ln)), None)
            (after_line.setdefault(idx, []) if idx is not None else tail).append(block)
        else:
            tail.append(block)
        notes["additions"] += 1

    for conflict in review.get("conflicts") or []:
        if isinstance(conflict, dict) and (conflict.get("extracted") or conflict.get("page")):
            notes["conflicts"].append({"extracted": str(conflict.get("extracted") or "")[:300],
                                       "page": str(conflict.get("page") or "")[:300]})

    for table in review.get("tables") or []:
        md = str((table or {}).get("markdown") or "").strip() if isinstance(table, dict) else ""
        words = _plain_words(md)
        if md and words and len(words & code_words) / len(words) >= float(cfg.get("table_layout_word_match", 0.98)):
            notes["tables"].append(md)

    out: List[str] = list(head)
    for i, ln in enumerate(lines):
        out.append(ln)
        out.extend(after_line.get(i, []))
    out.extend(tail)
    return "\n".join(out).strip(), notes


def _read_pdf_verbatim(
    file_path: Path,
    *,
    root_dir: Path,
    doc_id: str,
    cache_root: Path,
    vision_cfg: Dict[str, Any],
    groq_client: Optional[GroqClient] = None,
    cancel_event: Optional[threading.Event] = None,
    on_event: Optional[ReadingEvent] = None,
) -> Tuple[str, int, List[ExtractedSection], List[ExtractedTable], List[str], Dict[str, Any]]:
    """Code first, Qwen review: code reads every page and its text is kept as the base. Pages code cannot fully read
    (pictures with text, tables, garbled fonts, critical pages) get a Qwen review that returns only what is missing or
    wrong; scanned pages are transcribed by Qwen. Calls run in parallel, priority pages first, paced by the shared
    rate limiter; every finished page is cached, so a stopped run resumes. Emits `ReadingEvent`s."""
    import fitz

    from server.llm.groq_client import llm_context, run_parallel

    cfg = vision_cfg
    emit: ReadingEvent = on_event or (lambda kind, data: None)
    priority_n = max(1, int(cfg.get("preliminary_after_pages") or 15))
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Job stopped by user.")

    def priority_ready(pages: Dict[int, str], scores: Dict[int, float], total: int) -> None:
        chosen = sorted(sorted(scores, key=lambda n: (-scores[n], n))[:priority_n])  # most relevant, in page order
        emit("priority_ready", {"document": file_path.name, "pages": len(chosen), "pages_total": total,
                                "markdown": "\n\n".join(f"### [Page {n}]\n{pages.get(n, '')}" for n in chosen)})

    sig = stage1_config_sig(cfg)
    cache_dir = cache_root / doc_id
    bundle_file = cache_dir / "stage1_bundle.json"
    if bundle_file.is_file():
        cached = read_json_safe(bundle_file, default={})
        if isinstance(cached, dict) and cached.get("config_sig") == sig and cached.get("markdown"):
            rows = list(cached.get("capture_report") or [])
            priority_ready(_page_markdown_by_number(str(cached["markdown"])),
                           {int(r["page"]): float(r.get("score") or 0) for r in rows}, int(cached.get("page_count") or 1))
            return (
                str(cached["markdown"]),
                int(cached.get("page_count") or 1),
                [ExtractedSection.model_validate(s) for s in (cached.get("sections") or [])],
                [ExtractedTable.model_validate(t) for t in (cached.get("tables") or [])],
                list(cached.get("warnings") or []),
                {**dict(cached.get("summary") or {}), "capture_report": rows},
            )

    warnings: List[str] = []
    pages: Dict[int, PageTriageResult] = {}
    page_md: Dict[int, str] = {}
    page_tables: Dict[int, List[ExtractedTable]] = {}
    report: Dict[int, Dict[str, Any]] = {}
    scores: Dict[int, float] = {}

    def digital_tables(t: PageTriageResult) -> List[ExtractedTable]:
        return [ExtractedTable(table_id=f"tbl_p{t.page_no}_{i}", citation=raw["citation"], parent_section=raw["citation"],
                               headers=raw.get("headers") or [], rows=raw.get("rows") or [],
                               row_count=int(raw.get("row_count") or 0), markdown=raw["markdown"])
                for i, raw in enumerate(t.digital_tables, start=1)]

    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST")) and groq_client is None and not cfg.get("force_in_tests")
    client = None
    if cfg.get("enabled", True) and not in_pytest:
        client = groq_client or GroqClient(root_dir, model=cfg["model"])
        if not client.is_configured():
            client = None

    page_cache = cache_dir / f"pages_{sig}"
    render_slots = threading.BoundedSemaphore(max(1, int(cfg.get("max_render_parallel") or 2)))
    model = str(cfg["model"])

    def renderer(page_no: int) -> Callable[[float], bytes]:
        def render(scale: float = 1.0) -> bytes:
            dpi = int(cfg["dpi"]) * scale
            with render_slots:  # pages rendered at once are capped: each image costs 5-15 MB
                pdf = fitz.open(str(file_path))
                try:
                    return pdf[page_no - 1].get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=False).tobytes("png")
                finally:
                    pdf.close()
        return render

    def read_page(t: PageTriageResult) -> Dict[str, Any]:
        cache_file = page_cache / f"p{t.page_no:03d}.json"
        if cache_file.is_file():
            hit = read_json_safe(cache_file, default=None)
            if isinstance(hit, dict) and "md" in hit:
                return hit
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Job stopped by user.")
        label = f"Document: {file_path.name}, page {t.page_no}"
        render = renderer(t.page_no)
        tokens = 0
        with llm_context(step="read", document=file_path.name, page=t.page_no, route=t.route):
            if t.route == "transcribe":
                text, doubt, tokens = qwen_transcribe_checked(client, model, render, label, int(cfg["max_output_tokens"]),
                                                              second_read=bool(cfg.get("second_read_on_doubt", True)))
                md = text or t.digital_markdown
                tables = [tb.model_dump() for tb in _extract_tables_from_md(md, f"Page {t.page_no}", 1)]
                row: Dict[str, Any] = {"status": "needs_review" if doubt else "ok", "doubt": doubt}
            else:
                png = render()
                review, tokens = qwen_review(client, model, png, label, t.digital_markdown,
                                             want_tables="table" in t.vision_reasons and not t.digital_tables,
                                             max_tokens=int(cfg["gap_max_output_tokens"]))
                if review is None:
                    md, tables = t.digital_markdown, []
                    row = {"status": "needs_review", "doubt": "unreadable_review"}
                else:
                    def confirm(text: str) -> bool:
                        nonlocal tokens
                        present, used = qwen_confirm(client, model, png, text)
                        tokens += used
                        return present

                    critical = any(r.startswith("critical") for r in t.vision_reasons)
                    use_confirm = confirm if critical and cfg.get("confirm_figures_on_critical", True) else None
                    md, notes = _merge_review(t.digital_markdown, review, cfg, use_confirm)
                    tables = [tb.model_dump() for tb in _extract_tables_from_md(
                        "\n\n".join(notes["tables"]), f"Page {t.page_no}", 1)]
                    conflicted = bool(notes["conflicts"]) and cfg.get("on_conflict", "review") == "review"
                    row = {"status": "needs_review" if conflicted else "ok", "additions": notes["additions"],
                           "conflicts": len(notes["conflicts"]), "conflict_details": notes["conflicts"],
                           "unconfirmed": notes["unconfirmed"]}
        result = {"md": md, "tables": tables, "row": {**row, "tokens": tokens}}
        page_cache.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        return result

    # The scan feeds the reading: a page that needs Qwen is sent as soon as code has scanned it. The most relevant
    # pages are known once every page is scanned; `priority_ready` fires when those of them that need Qwen are read.
    progress = {"done": 0, "queued": 0, "tokens": 0}
    state: Dict[str, Any] = {"waiting": None, "done": set()}

    def page_done(t: PageTriageResult, result: Dict[str, Any]) -> None:
        page_md[t.page_no] = str(result.get("md") or "")
        extra = [ExtractedTable.model_validate(tb) for tb in result.get("tables") or []]
        page_tables[t.page_no] = (extra if t.route == "transcribe" else page_tables.get(t.page_no, []) + extra)
        report[t.page_no].update(result.get("row") or {})
        progress["tokens"] += int((result.get("row") or {}).get("tokens") or 0)
        progress["done"] += 1
        state["done"].add(t.page_no)
        emit("page_read", {"document": file_path.name, "done": progress["done"], "total": progress["queued"]})
        waiting = state["waiting"]
        if waiting is not None and t.page_no in waiting:
            waiting.discard(t.page_no)
            if not waiting:
                priority_ready(page_md, scores, len(pages))

    def scanned() -> Iterator[PageTriageResult]:
        for t in iter_pdf_pages(file_path, cfg, int(cfg.get("scan_workers") or 1)):
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Job stopped by user.")
            pages[t.page_no], page_md[t.page_no], scores[t.page_no] = t, t.digital_markdown, t.score
            report[t.page_no] = {"page": t.page_no, "route": t.route, "reasons": t.vision_reasons, "score": t.score,
                                 "status": "ok", "additions": 0, "conflicts": 0, "doubt": None, "tokens": 0}
            if t.route != "transcribe":
                page_tables[t.page_no] = digital_tables(t)
            if t.route != "code" and client is not None:
                progress["queued"] += 1
                yield t
        priority = sorted(scores, key=lambda n: (-scores[n], n))[:priority_n]
        state["waiting"] = {n for n in priority if pages[n].route != "code" and n not in state["done"]} if client else set()
        if not state["waiting"]:
            priority_ready(page_md, scores, len(pages))

    # a stop, the daily cap or an API failure stops the document here
    run_parallel(read_page, scanned(), workers=int(cfg.get("max_parallel_calls") or 2), on_done=page_done)

    triage = [pages[n] for n in sorted(pages)]
    work = [t for t in triage if t.route != "code"]
    if work and client is None:
        if not cfg.get("enabled", True):
            warnings.append("Qwen reading is turned off (reading.enabled: false).")
        elif not in_pytest:
            warnings.append("Qwen reading skipped: GROQ_API_KEY is not configured.")
        for t in work:
            report[t.page_no]["status"] = "unread" if t.route == "transcribe" else "code_only"
        unread = [t.page_no for t in work if t.route == "transcribe"]
        if unread:
            warnings.append(f"Page(s) {unread} need Qwen to be read (scanned or picture pages) and were not read.")

    parts: List[str] = [f"# Source Document: {file_path.name}", ""]
    sections: List[ExtractedSection] = []
    tables: List[ExtractedTable] = []
    for t in triage:
        body = (page_md.get(t.page_no) or "").strip()
        parts.append(f"### [Page {t.page_no}]")
        if body:
            parts.append(body)
        parts.append("")
        sections.append(ExtractedSection(section_id=f"P{t.page_no:03d}", title=f"Page {t.page_no}", level=3,
                                         citation=f"Page {t.page_no}"))
        for i, tb in enumerate(page_tables.get(t.page_no, []), start=1):
            tables.append(tb.model_copy(update={"table_id": f"tbl_{len(tables) + 1:03d}_p{t.page_no}"}))

    rows = [report[t.page_no] for t in triage]
    needs_review = [r["page"] for r in rows if r["status"] in ("needs_review", "unread")]
    if needs_review:
        warnings.append(f"Page(s) {needs_review} need a person to check them (see the capture report).")
    summary = {
        "reading_mode": cfg.get("mode"),
        "pages": len(triage),
        "code_pages": sum(1 for r in rows if r["route"] == "code"),
        "reviewed_pages": sum(1 for r in rows if r["route"] == "review"),
        "transcribed_pages": sum(1 for r in rows if r["route"] == "transcribe"),
        "additions": sum(int(r.get("additions") or 0) for r in rows),
        "conflicts": sum(int(r.get("conflicts") or 0) for r in rows),
        "needs_review_pages": needs_review,
        "ai_tokens": progress["tokens"],
        # older keys kept for screens that read them
        "digital_pages": sum(1 for r in rows if r["route"] == "code"),
        "vlm_pages": sum(1 for r in rows if r["route"] != "code"),
        "vlm_tokens": progress["tokens"],
    }
    raw_md = "\n".join(parts).strip() + "\n"
    cache_dir.mkdir(parents=True, exist_ok=True)
    bundle_file.write_text(json.dumps({
        "config_sig": sig, "doc_id": doc_id, "page_count": len(triage), "markdown": raw_md,
        "sections": [s.model_dump() for s in sections], "tables": [tb.model_dump() for tb in tables],
        "warnings": warnings, "summary": summary, "capture_report": rows,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    summary["capture_report"] = rows
    return raw_md, max(len(triage), 1), sections, tables, warnings, summary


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
    """An image attachment is a scanned page: Qwen transcribes it (read again when the first reading is in doubt)."""
    import mimetypes

    from server.llm.groq_client import llm_context

    warnings: List[str] = []
    md_body = ""
    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST")) and groq_client is None
    client = None if in_pytest or not vision_cfg.get("enabled", True) else (
        groq_client or GroqClient(root_dir, model=str(vision_cfg.get("model") or DEFAULT_VISION_MODEL)))
    if client is not None and client.is_configured():
        image = file_path.read_bytes()
        mime = mimetypes.guess_type(file_path.name)[0] or "image/png"
        with llm_context(step="read", document=file_path.name, page=1, route="transcribe"):
            md_body, doubt, _ = qwen_transcribe_checked(
                client, str(vision_cfg.get("model") or DEFAULT_VISION_MODEL), lambda scale: image,
                f"Image attachment: {file_path.name}", int(vision_cfg.get("max_output_tokens") or 4096),
                second_read=False, mime=mime)  # the file has one resolution: a second read cannot sharpen it
        if doubt:
            warnings.append(f"[{file_path.name}] Qwen's reading is in doubt ({doubt.replace('_', ' ')}): check it by hand.")
    else:
        warnings.append(f"[{file_path.name}] Image attachment not read: Qwen reading is off or GROQ_API_KEY is not configured.")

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
        self.vision_cfg: Dict[str, Any] = reading_settings(self.root_dir)
        rel_cache = str((q_cfg.get("doc_reader") or {}).get("cache_dir") or "engines/qualifier/data/.cache")
        self.shared_cache_dir = (self.root_dir / rel_cache).resolve()

    def parse_single(
        self,
        file_path: Path,
        *,
        cancel_event: Optional[threading.Event] = None,
        on_event: Optional[ReadingEvent] = None,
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
                on_event=on_event,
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
        on_event: Optional[ReadingEvent] = None,
    ) -> ParsedDocument:
        """Extracts lossless raw solicitation content into `evidence/.reader_cache/` without finalizing Doc 2 yet.
        `on_event` receives every document's reading events (see `ReadingEvent`)."""
        clean_paths = [p for p in file_paths if p.exists()]
        if not clean_paths:
            raise FileNotFoundError("No valid RFP documents provided.")

        ws_id = rfp_id or workspace_dir.name
        profiler = StageProfiler(self.root_dir, "intake_reader", rfp_id=ws_id)
        unpack_root = workspace_dir / "evidence" / self.CACHE_SUBDIR / "unpacked"
        unpack_res = unpack_and_collect_documents(clean_paths, extract_root=unpack_root)
        target_paths = unpack_res.files if unpack_res.files else clean_paths

        captures: List[Dict[str, Any]] = []  # per document: how each page was read (capture report)

        def note_capture(label: str, parsed: ParsedDocument) -> None:
            tele = parsed.extraction_telemetry or {}
            if tele.get("capture_report"):
                captures.append({"document": label, "summary": {k: v for k, v in tele.items() if k != "capture_report"},
                                 "pages": tele["capture_report"]})

        with profiler.phase("verbatim_read", category="extraction", metadata={"file_count": len(target_paths), "unpacked_archives": len(unpack_res.unpacked_archives)}):
            if len(target_paths) == 1 and not unpack_res.warnings:
                parsed_doc = self.parse_single(target_paths[0], cancel_event=cancel_event, on_event=on_event)
                note_capture(unpack_res.display_names.get(target_paths[0], target_paths[0].name), parsed_doc)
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
                    single = self.parse_single(p, cancel_event=cancel_event, on_event=on_event)
                    note_capture(label, single)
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
        if captures:  # every page's route (code, review, transcribe), why, additions, conflicts and status
            (cache_dir / "capture_report.json").write_text(
                json.dumps({"documents": captures}, indent=2, ensure_ascii=False), encoding="utf-8")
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
