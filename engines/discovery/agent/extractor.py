"""Leaf-Row HTML Listing Extractors, Recipe Runner, & <=8K Compact DOM Digest.

Uses dictionary lists from `engines/discovery/config/dictionaries.yaml` (`DiscoveryDictionaries`)
for nav-skip labels, generic icon link labels, status tokens, and downloadable extensions.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
import hashlib
import html as html_lib
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from bs4 import BeautifulSoup
import httpx

from engines.discovery.agent.fetcher import allowed_domain_set, fetch_html_resilient, safe_url
from engines.discovery.core.auth import (
    authenticate_portal_session,
    get_portal_auth_headers_and_state,
    mark_session_status,
    redact_secrets,
)
from engines.discovery.core.schemas import AuthMode, DiscoveryDictionaries, PortalRecipe, PortalSource, ScrapedListing, SourceFetchStatus

_DEFAULT_DICTS = DiscoveryDictionaries()
_DATE_RE = re.compile(
    r"\b(?:"
    r"\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}"
    r"|\d{1,2}(?:st|nd|rd|th)?[-\s]+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)[a-z]*[-\s,]+\d{2,4}(?:\s+\d{1,2}:\d{2}\s*(?:AM|PM)?)?"
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}(?:\s+\d{1,2}:\d{2}\s*(?:AM|PM)?)?"
    r")\b",
    re.I,
)
_REF_RE = re.compile(
    r"\b(?:"
    r"TS\d{6,}[A-Z]?"
    r"|P\d{5,}"
    r"|S-\d{8,}"
    r"|NT-\d{2}/\d{2}/\d{4}-\d+"
    r"|T-\d+/\d{2}/[A-Z0-9]+"
    r"|(?:RFP|RFQ|EOI|TOR|NIT|TENDER|REF(?:ERENCE)?|NO)\s*(?:NO\.?|#|:|-)\s*(?=[A-Z0-9/_-]*\d)[A-Z0-9][A-Z0-9/_-]{1,32}"
    r"|[A-Z]{2,8}[-/]\d{2,6}(?:[-/][A-Z0-9]+)*"
    r")\b",
    re.I,
)
_PAGINATION_RE = re.compile(r"\b(next|more|page\s*\d+|»|›|>|load\s+more)\b", re.I)
_SEARCH_ATTR_RE = re.compile(r"(search|keyword|query|tender|filter)", re.I)
_FILE_SIZE_RE = re.compile(r"^\d+(?:\.\d+)?\s*(?:kb|mb|gb|bytes?)$", re.I)
_PROC_METHOD_RE = re.compile(r"\b(?:single\s+stage|two\s+envelope|one\s+envelope|prequalification)\b", re.I)
_NON_TENDER_URL_RE = re.compile(
    r"/(?:digital-banking|mobile-banking|internet-banking|digital-onboarding|zarai-rehnuma[^/]*|"
    r"accounts|loans|cards|about-us|board-of-directors|atm-branch-locator|"
    r"customer-awareness|customer-complaints|glossary|privacy-policy|terms|career|careers|"
    r"hr-intranet|forms-applications|csr|investor-relations|contact-directory|contact-us|faqs?|"
    r"branch-network|branche?-locator|islamic-banking|unclaimed-deposits|right-of-access|credit-rating|"
    r"women-financial-services|financial-inclusion|floriculture)(?:/|$)|/index(?:urdu)?\.aspx$|(?:^|/)invoice/",
    re.I,
)
_TENDER_LIST_ITEM_RE = re.compile(
    r"\b(?:tender|rfp|rfq|eoi|tor|bid|procurement|nit|corrigend\w*|quotation|auction|enlistment|pre-?qualification|notice)\b",
    re.I,
)


def _strip_layout_chrome(soup: BeautifulSoup) -> BeautifulSoup:
    """Removes site-wide header/nav/footer chrome so global menus & footer PDFs never leak into tender listings."""
    for sel in ("header", "nav", "footer", "aside", "[role='navigation']", "[role='banner']", "[role='contentinfo']"):
        for tag in soup.select(sel):
            tag.decompose()
    return soup


def _ext_dict_sets(dictionaries: Optional[DiscoveryDictionaries]) -> Tuple[Set[str], Set[str], Set[str], Set[str]]:
    ed = (dictionaries or _DEFAULT_DICTS).extractor_dictionaries
    return (
        {e.lower() for e in ed.downloadable_extensions},
        {s.lower() for s in ed.nav_skip_labels},
        {s.lower() for s in ed.generic_anchor_labels},
        {s.lower() for s in ed.non_tender_status_labels},
    )


def _is_ignored_attachment_url(url: str) -> bool:
    return bool(re.search(r"/(?:invoice|ber-|rule[-_ ]?50|evaluation[-_ ]?report)", url, re.I))


def _is_download_anchor(url: str, anchor_text: str, dl_exts: Set[str]) -> bool:
    """Matches direct file extensions, /pdf?file= endpoints, and explicit Download buttons while skipping HTML detail routes."""
    if not url or _is_ignored_attachment_url(url):
        return False
    parsed = urlparse(url)
    path_low = parsed.path.lower()
    if any(path_low.endswith(ext) for ext in dl_exts):
        return True
    if path_low.rstrip("/").endswith("/pdf"):
        return True
    q_low = parsed.query.lower()
    if any(f"{ext}" in q_low for ext in dl_exts) or "download" in url.lower():
        return True
    if re.search(r"\bdownload\b", anchor_text or "", re.I) and "tender-detail" not in path_low and "/procurements/" not in path_low:
        return True
    return False


def _collect_attachments(
    container: Any, base_url: str, allowed_domains: Optional[Set[str]], dl_exts: Set[str]
) -> List[str]:
    urls: List[str] = []
    for a in container.find_all("a", href=True):
        safe = safe_url(str(a["href"]), base_url, allowed_domains)
        txt = a.get_text(" ", strip=True)
        if safe and _is_download_anchor(safe, txt, dl_exts) and safe not in urls:
            urls.append(safe)
    return urls


def extract_attachment_urls_from_html(
    html: str, *, base_url: str, allowed_domains: Optional[Set[str]] = None, dictionaries: Optional[DiscoveryDictionaries] = None
) -> List[str]:
    """Collects valid downloadable document links from main tender detail content (excluding site header/nav/footer)."""
    dl_exts, _, _, _ = _ext_dict_sets(dictionaries)
    soup = _strip_layout_chrome(BeautifulSoup(html or "", "html.parser"))
    urls: List[str] = []
    # Prioritize links captured directly from detail tabs / child iframes (e.g. EPADS pa.epads.gov.pk)
    captured = soup.find(id="rfp-captured-attachments")
    if captured is not None:
        for u in _collect_attachments(captured, base_url, allowed_domains, dl_exts):
            if u not in urls:
                urls.append(u)
    content_root = soup.select_one("main, article, #content, .entry-content, .tender-detail") or soup
    for u in _collect_attachments(content_root, base_url, allowed_domains, dl_exts):
        if u not in urls:
            urls.append(u)
    if not urls and content_root is not soup:
        for u in _collect_attachments(soup, base_url, allowed_domains, dl_exts):
            if u not in urls:
                urls.append(u)
    return urls


def _clean_extracted_title(raw_title: str) -> str:
    txt = html_lib.unescape(raw_title or "")
    txt = re.sub(r"^[>\s•|–-]+", "", re.sub(r"\s+", " ", txt).strip()).strip()
    # Strip duplicated PPRA title/detail echoes like "FOO BAR BAZ FOO BAR BAZ"
    if len(txt) >= 30:
        half = len(txt) // 2
        left, right = txt[:half].strip(), txt[half:].strip()
        if left and right.startswith(left[: max(18, len(left) - 4)]):
            txt = left
    # Strip trailing extension from pure document filename titles (e.g. "BOK Tender NO 57.pdf" -> "BOK Tender NO 57")
    if re.search(r"\.(?:pdf|xlsx?|docx?)$", txt, re.I) and " " in txt:
        txt = re.sub(r"\.(?:pdf|xlsx?|docx?)$", "", txt, flags=re.I).strip()
    return txt


def _pick_descriptive_title(
    cells: List[str], anchor_text: str, nav_skip: Set[str], generic_labels: Set[str], status_labels: Set[str]
) -> str:
    clean_anchor = _clean_extracted_title(anchor_text)
    if len(clean_anchor) >= 12 and clean_anchor.lower() not in generic_labels:
        return clean_anchor
    candidates = [
        _clean_extracted_title(c)
        for c in cells
        if len(c) >= 12
        and c.lower() not in nav_skip
        and c.lower() not in generic_labels
        and c.lower() not in status_labels
        and not _DATE_RE.fullmatch(c)
        and not _FILE_SIZE_RE.fullmatch(c)
        and not re.fullmatch(r"[\d\s|.-]+", c)
    ]
    return max(candidates, key=len) if candidates else clean_anchor


def _extract_table_col_map(table: Any) -> Tuple[Dict[str, List[int]], bool]:
    """Maps `<th>` column headers to semantic roles and flags tables explicitly dedicated to post-bid reports."""
    header_rows: List[List[str]] = []
    thead = table.find("thead")
    candidate_trs = thead.find_all("tr") if thead else [tr for tr in table.find_all("tr")[:3] if tr.find("th")]
    for tr in candidate_trs:
        if tr.find_parent("table") is not table:
            continue
        ths = tr.find_all("th")
        if ths:
            header_rows.append([re.sub(r"\s+", " ", th.get_text(" ", strip=True)).strip().lower() for th in ths])

    col_map: Dict[str, List[int]] = {
        "ref": [], "title": [], "org": [], "category": [],
        "pub_date": [], "close_date": [], "detail": [], "docs": [], "post_bid": [],
    }
    if not header_rows:
        return col_map, False

    # Prefer the cleanest compact header row (not an expanded wrapper row echoing full page search controls)
    headers = min(header_rows, key=lambda h: sum(len(c) for c in h))
    joined_headers = " ".join(headers)
    is_post_bid_table = "evaluation report" in joined_headers and "closing date" not in joined_headers and "close date" not in joined_headers

    for idx, h in enumerate(headers):
        if any(k in h for k in ("nit id", "tender no", "tender id", "reference", "ref no", "rfp no")):
            col_map["ref"].append(idx)
        elif any(k in h for k in ("procurement title", "procurement name", "tender name", "tender description", "tender details", "tender subject", "attachment")) or h == "title":
            col_map["title"].append(idx)
        elif any(k in h for k in ("department", "organization", "procuring agency", "agency", "ministry", "entity")):
            col_map["org"].append(idx)
        elif any(k in h for k in ("type/procedure", "category", "procedure")) or h == "type":
            col_map["category"].append(idx)
        elif any(k in h for k in ("publish date", "publishing date", "published date", "advertisement date", "advertised")):
            col_map["pub_date"].append(idx)
        elif any(k in h for k in ("close date", "closing date", "closing", "expiry date", "deadline")):
            col_map["close_date"].append(idx)
        elif any(k in h for k in ("bid evaluation", "evaluation report", "contract evaluation", "rule 50")):
            col_map["post_bid"].append(idx)
        elif any(k in h for k in ("details", "detail", "actions", "action")):
            col_map["detail"].append(idx)
        elif any(k in h for k in ("tender notice", "bidding document", "documents", "download", "corrigendum", "advertisment", "advertisement")):
            col_map["docs"].append(idx)

    return col_map, is_post_bid_table


def _looks_like_non_org(val: str, status_labels: Set[str]) -> bool:
    clean = (val or "").strip()
    if not clean or len(clean) < 3:
        return True
    low = clean.lower()
    return bool(
        low in status_labels
        or _DATE_RE.fullmatch(clean)
        or _FILE_SIZE_RE.fullmatch(clean)
        or _PROC_METHOD_RE.search(clean)
        or re.fullmatch(r"[\d\s|./-]+", clean)
    )


def _extract_subrow_org(next_tr: Any) -> str:
    """Extracts `Organization ...` from PPRA-style paired detail sub-rows (`colspan` row after primary row)."""
    if next_tr is None or next_tr.find("a", href=True):
        return ""
    tds = next_tr.find_all("td")
    if len(tds) > 2:
        return ""
    txt = re.sub(r"\s+", " ", next_tr.get_text(" ", strip=True)).strip()
    m = re.match(r"^Organization\s*:?\s*(.+)$", txt, re.I)
    return m.group(1).strip()[:180] if m else ""


_PUBLISHED_LABEL_RE = re.compile(
    r"(?:published(?:\s+on)?|publish(?:ed|ing)?\s*date|posted(?:\s+on)?|advertisement\s*date|advertised(?:\s+on)?)\s*[:\-|]*\s*([^\n|;]{4,56})",
    re.I,
)
_DEADLINE_LABEL_RE = re.compile(
    r"(?:closing\s*(?:date(?:\s*&\s*time)?|on)|close\s*date|last\s*date(?:\s+for\s+submission)?|due\s*date|submission\s*deadline|deadline)\s*[:\-|]*\s*([^\n|;]{4,56})",
    re.I,
)
_REL_DEADLINE_RE = re.compile(
    r"(?:closing\s*(?:on|date)|will\s+end\s+in)\s*[:\-|]*\s*"
    r"(?:(\d+)\s*d(?:ays?)?)?[\s,|]*(?:(\d+)\s*(?:hours?|hrs?|h))?[\s,|]*(?:(\d+)\s*(?:minutes?|mins?|m))?(?:\s*\d+\s*seconds?)?\s*(?:left\b)?",
    re.I,
)
_OPENING_LABEL_RE = re.compile(
    r"(?:opening\s*date|bid\s+opening|tender\s+opening)\s*[:\-]?\s*([^\n|;]{4,48})",
    re.I,
)


def _extract_labeled_dates(text: str, *, reference_dt: Optional[datetime] = None) -> Tuple[Optional[str], Optional[str], str]:
    """Extracts labeled published and deadline dates (including relative EPADS countdowns) independently."""
    raw = text or ""
    pub_val: Optional[str] = None
    ddl_val: Optional[str] = None
    m_pub = _PUBLISHED_LABEL_RE.search(raw)
    if m_pub:
        found = _DATE_RE.findall(m_pub.group(1))
        if found:
            pub_val = found[0].strip()
    m_ddl = _DEADLINE_LABEL_RE.search(raw)
    if m_ddl:
        found = _DATE_RE.findall(m_ddl.group(1))
        if found:
            ddl_val = found[0].strip()
    if not ddl_val:
        m_rel = _REL_DEADLINE_RE.search(raw)
        if m_rel and any(m_rel.groups()):
            ref = reference_dt or datetime.now()
            days_i = int(m_rel.group(1) or 0)
            hours_i = int(m_rel.group(2) or 0)
            mins_i = int(m_rel.group(3) or 0)
            target = ref + timedelta(days=days_i, hours=hours_i, minutes=mins_i)
            ddl_val = target.date().isoformat()
    if pub_val or ddl_val:
        return pub_val, ddl_val, "labeled_text"
    return None, None, ""


def _build_listing(
    portal_id: str, title: str, detail_url: str, row_text: str, container: Any, base_url: str,
    allowed: Optional[Set[str]], dl_exts: Set[str], org: str = "", category: str = "",
    tender_ref: str = "", pub: Optional[str] = None, ddl: Optional[str] = None,
    attachment_override: Optional[List[str]] = None,
) -> ScrapedListing:
    lbl_pub, lbl_ddl, lbl_src = _extract_labeled_dates(row_text)
    dates = _DATE_RE.findall(row_text)
    final_pub = pub or lbl_pub
    final_ddl = ddl or lbl_ddl
    if pub or ddl:
        date_conf, date_src = "extracted", "table_column"
    elif lbl_src:
        date_conf, date_src = "extracted", lbl_src
    elif len(dates) >= 2:
        final_pub = final_pub or dates[0]
        final_ddl = final_ddl or dates[-1]
        date_conf, date_src = "inferred", "unlabeled_multi_date"
    elif len(dates) == 1:
        # Keep single date as tentative deadline only if it is not clearly marked as opening/published date
        is_non_deadline = bool(_PUBLISHED_LABEL_RE.search(row_text) or _OPENING_LABEL_RE.search(row_text))
        if is_non_deadline and not final_pub:
            final_pub = dates[0]
            date_conf, date_src = "inferred", "single_published_or_opening"
        else:
            final_ddl = dates[0]
            date_conf, date_src = "ambiguous", "single_unlabeled_date"
    else:
        date_conf, date_src = "missing", ""

    m_ref = _REF_RE.search(row_text)
    return ScrapedListing(
        portal_id=portal_id,
        tender_ref=html_lib.unescape(tender_ref or (m_ref.group(0).strip() if m_ref else ""))[:80],
        title=_clean_extracted_title(title)[:300],
        organization=html_lib.unescape(org or "").strip()[:200],
        category=html_lib.unescape(category or "").strip()[:120],
        published_date=final_pub,
        deadline=final_ddl,
        date_confidence=date_conf,
        date_source=date_src,
        summary=html_lib.unescape(row_text or "")[:500],
        detail_url=detail_url,
        attachment_urls=attachment_override if attachment_override is not None else _collect_attachments(container, base_url, allowed, dl_exts),
    )


def extract_listings_from_html(
    html: str, *, portal_id: str, base_url: str, allowed_domains: Optional[Set[str]] = None, dictionaries: Optional[DiscoveryDictionaries] = None
) -> List[ScrapedListing]:
    """Header-aware table & content extractor that skips layout nav chrome and post-bid evaluation reports."""
    dl_exts, nav_skip, generic_labels, status_labels = _ext_dict_sets(dictionaries)
    soup = BeautifulSoup(html or "", "html.parser")
    listings: List[ScrapedListing] = []
    seen: Set[Tuple[str, str]] = set()

    for table in soup.find_all("table"):
        col_map, is_post_bid_table = _extract_table_col_map(table)
        if is_post_bid_table:
            continue

        has_schema = any(col_map[k] for k in ("title", "close_date", "pub_date", "org", "ref", "docs"))
        # Filter out pure site-header / layout tables lacking column headers & tender context
        trs = [tr for tr in table.find_all("tr") if tr.find_parent("table") is table and not tr.find("table")]
        if not trs:
            continue

        skip_post_bid_cols = set(col_map["post_bid"])
        for row_idx, tr in enumerate(trs):
            if tr.find("th"):
                continue
            tds = tr.find_all("td")
            if len(tds) < 2:
                continue
            cells = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)).strip() for td in tds]
            if not any(cells):
                continue

            # Skip pagination footer rows (e.g. FWBL fooTable "1 2 3 ... »")
            if len(cells) == 1 or (tds[0].get("colspan") and not has_schema):
                continue

            # Skip rows that carry an active Bid Evaluation Report / Rule 50 notice instead of an open solicitation
            if skip_post_bid_cols and any(idx < len(cells) and cells[idx] for idx in skip_post_bid_cols):
                continue

            # Collect valid links outside excluded post-bid / invoice columns
            valid_links_by_col: Dict[int, List[Tuple[str, str]]] = {}
            all_anchors: List[Tuple[str, str]] = []
            row_attachments: List[str] = []
            for col_i, td in enumerate(tds):
                if col_i in skip_post_bid_cols:
                    continue
                for a in td.find_all("a", href=True):
                    txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
                    safe = safe_url(str(a["href"]), base_url, allowed_domains)
                    if not safe or _NON_TENDER_URL_RE.search(urlparse(safe).path):
                        continue
                    valid_links_by_col.setdefault(col_i, []).append((txt, safe))
                    if txt.lower() not in nav_skip and not re.fullmatch(r"\d+", txt):
                        all_anchors.append((txt, safe))
                    if _is_download_anchor(safe, txt, dl_exts) and safe not in row_attachments:
                        row_attachments.append(safe)

            if not all_anchors and not row_attachments:
                continue

            # Resolve fields strictly from mapped columns first; fall back carefully when schema is headerless
            def _pick_col_text(role: str) -> str:
                for idx in col_map[role]:
                    if 0 <= idx < len(cells) and cells[idx]:
                        val = cells[idx]
                        if val.lower() not in generic_labels and val.lower() not in nav_skip:
                            return val
                return ""

            def _pick_col_url(role: str) -> Optional[str]:
                for idx in col_map[role]:
                    for _, u in valid_links_by_col.get(idx, []):
                        return u
                return None

            title = _pick_col_text("title")
            if not title and col_map["title"]:
                for idx in col_map["title"]:
                    for txt, _ in valid_links_by_col.get(idx, []):
                        if len(txt) >= 6:
                            title = txt
                            break
            if not title:
                descriptive = [pair for pair in all_anchors if len(pair[0]) >= 8 and pair[0].lower() not in generic_labels]
                anchor_title = descriptive[0][0] if descriptive else (all_anchors[0][0] if all_anchors else "")
                title = _pick_descriptive_title(cells, anchor_title, nav_skip, generic_labels, status_labels)

            title = _clean_extracted_title(title)
            if len(title) < 10 or title.lower() in nav_skip or title.lower() in generic_labels:
                continue
            if re.match(r"^(?:ber(?:\s+hoisted|\s*-|\s*:)|bid\s+evaluation\s+report|contract\s+evaluation)\b", title, re.I):
                continue

            detail_url = (
                _pick_col_url("detail")
                or _pick_col_url("title")
                or _pick_col_url("docs")
                or next((u for txt, u in all_anchors if txt.lower() not in generic_labels), None)
                or (all_anchors[0][1] if all_anchors else None)
                or (row_attachments[0] if row_attachments else None)
            )
            if not detail_url:
                continue

            # Headerless layout tables must show real tender signals (PDF/document OR date OR tender ref) to keep out nav menus
            row_joined = " | ".join(c for c in cells if c)
            if not has_schema and not row_attachments and not _DATE_RE.search(row_joined) and not _REF_RE.search(row_joined):
                continue

            pub_date = _pick_col_text("pub_date") or None
            close_date = _pick_col_text("close_date") or None
            category = _pick_col_text("category")
            ref_txt = _pick_col_text("ref")

            next_tr = trs[row_idx + 1] if row_idx + 1 < len(trs) else None
            sub_org = _extract_subrow_org(next_tr)
            org = _pick_col_text("org") or sub_org
            if not org and not has_schema:
                org = next(
                    (c for c in reversed(cells) if 8 <= len(c) <= 90 and c != title and not _looks_like_non_org(c, status_labels)),
                    "",
                )
            elif _looks_like_non_org(org, status_labels):
                org = sub_org

            key = (title.lower(), detail_url)
            if key in seen:
                continue
            seen.add(key)

            listings.append(
                _build_listing(
                    portal_id,
                    title,
                    detail_url,
                    row_joined,
                    tr,
                    base_url,
                    allowed_domains,
                    dl_exts,
                    org=org,
                    category=category,
                    tender_ref=ref_txt,
                    pub=pub_date,
                    ddl=close_date,
                    attachment_override=row_attachments,
                )
            )

    # Run card/list extraction independently so partial table rows never suppress valid cards
    clean_soup = _strip_layout_chrome(BeautifulSoup(html or "", "html.parser"))
    content_root = clean_soup.select_one("main, #content, .entry-content, .tenders, .tender-list") or clean_soup
    for block in content_root.select("article, .tender-item, .opportunity-card, li"):
        if block.find_parent("table") is not None:
            continue
        for a in block.find_all("a", href=True):
            if _looks_disabled_pager(a):
                continue
            title = _clean_extracted_title(a.get_text(" ", strip=True))
            detail_url = safe_url(str(a["href"]), base_url, allowed_domains)
            if (
                detail_url
                and not _NON_TENDER_URL_RE.search(urlparse(detail_url).path)
                and len(title) >= 12
                and title.lower() not in nav_skip
                and title.lower() not in generic_labels
                and not re.fullmatch(r"(?:next|next\s*page|previous|prev|\d+|›|»|>|<)", title, re.I)
                and (title.lower(), detail_url) not in seen
            ):
                txt = re.sub(r"\s+", " ", block.get_text(" ", strip=True)).strip()
                cls_tokens = {str(c).lower() for c in (block.get("class") or [])}
                is_explicit_card = bool(cls_tokens & {"tender-item", "opportunity-card"}) or block.name == "article"
                url_low = urlparse(detail_url).path.lower()
                has_tender_signal = (
                    any(url_low.endswith(e) for e in dl_exts)
                    or "download" in detail_url.lower()
                    or bool(_DATE_RE.search(txt))
                    or bool(_REF_RE.search(txt))
                    or bool(_TENDER_LIST_ITEM_RE.search(f"{txt} {detail_url}"))
                )
                if not is_explicit_card and not has_tender_signal:
                    continue
                seen.add((title.lower(), detail_url))
                listings.append(_build_listing(portal_id, title, detail_url, txt, block, base_url, allowed_domains, dl_exts))
                break
    return listings


def extract_listings_with_recipe(
    html: str, *, recipe: PortalRecipe, base_url: str, allowed_domains: Optional[Set[str]] = None, dictionaries: Optional[DiscoveryDictionaries] = None
) -> List[ScrapedListing]:
    """Executes a saved CSS `PortalRecipe` deterministically with 0 LLM tokens."""
    dl_exts, nav_skip, generic_labels, status_labels = _ext_dict_sets(dictionaries)
    soup = BeautifulSoup(html or "", "html.parser")
    listings: List[ScrapedListing] = []
    seen: Set[Tuple[str, str]] = set()
    for row in soup.select(recipe.row_selector or "tr"):
        if (row.name == "tr" and not row.find("td")) or row.find("table"):
            continue
        tds = row.find_all("td")
        cells = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)).strip() for c in (tds or row.find_all(["th", "td"]))]
        anchor = tds[recipe.link_column].find("a", href=True) if recipe.link_column is not None and 0 <= recipe.link_column < len(tds) else None
        anchor = anchor or (row.select_one(recipe.link_selector) if recipe.link_selector else None) or row.find("a", href=True)
        detail_url = safe_url(str(anchor.get("href") or ""), base_url, allowed_domains) if anchor else None
        if not detail_url or anchor is None:
            continue
        title = (cells[recipe.title_column] if recipe.title_column is not None and 0 <= recipe.title_column < len(cells) else "") or _pick_descriptive_title(cells, anchor.get_text(" ", strip=True), nav_skip, generic_labels, status_labels)
        if len(title) < 6 or (title.lower(), detail_url) in seen:
            continue
        seen.add((title.lower(), detail_url))
        picked_dates = [cells[i] for i in recipe.date_columns if 0 <= i < len(cells) and cells[i]]
        pub, ddl = (picked_dates[0], picked_dates[-1]) if len(picked_dates) >= 2 else (None, picked_dates[0] if picked_dates else None)
        org = cells[recipe.organization_column] if recipe.organization_column is not None and 0 <= recipe.organization_column < len(cells) else ""
        item = _build_listing(recipe.portal_id, title, detail_url, " | ".join(cells) or row.get_text(" ", strip=True), row, base_url, allowed_domains, dl_exts, org=org, pub=pub, ddl=ddl)
        if recipe.detail_attachment_selector:
            for extra in row.select(recipe.detail_attachment_selector):
                att = safe_url(str(extra.get("href") or ""), base_url, allowed_domains)
                if att and att not in item.attachment_urls:
                    item.attachment_urls.append(att)
        listings.append(item)
    return listings


def build_compact_dom_digest(
    html: str, *, base_url: str, allowed_domains: Optional[Set[str]] = None, max_chars: int = 8000, max_rows: int = 25, row_offset: int = 0
) -> str:
    """Strips script/style/wrapper noise and compiles a `<= max_chars` fenced `<untrusted_web_content>` digest."""
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup.find_all(["script", "style", "noscript", "svg", "iframe"]):
        tag.decompose()
    hint = lambda el: f"#{el['id']}" if el.get("id") else (f"{el.name}.{'.'.join(el['class'][:2])}" if el.get("class") else el.name)
    searches = [
        hint(i) for i in soup.find_all(["input", "select"])
        if str(i.get("type") or "").lower() not in {"hidden", "submit", "button"}
        and (_SEARCH_ATTR_RE.search(" ".join(str(i.get(k) or "") for k in ("id", "name", "placeholder", "class"))) or i.get("type") == "search")
    ][:5]
    pagers = [
        f"{re.sub(r'\\s+', ' ', c.get_text(' ', strip=True))!r} ({hint(c)})"
        for c in soup.find_all(["a", "button"])
        if 0 < len(c.get_text(" ", strip=True)) <= 40 and _PAGINATION_RE.search(c.get_text(" ", strip=True))
    ][:6]

    links: List[str] = []
    seen_urls: Dict[str, str] = {}

    def _reg(a: Any) -> Optional[str]:
        safe = safe_url(str(a.get("href") or ""), base_url, allowed_domains)
        if not safe:
            return None
        if safe not in seen_urls:
            seen_urls[safe] = f"#L{len(links) + 1}"
            links.append(f"{seen_urls[safe]}: [{re.sub(r'\\s+', ' ', a.get_text(' ', strip=True))[:80] or 'link'}] -> {safe}")
        return seen_urls[safe]

    leaf_rows = [
        tr for tr in soup.find_all("tr")
        if not tr.find("table") and any(c.get_text(" ", strip=True) or tr.find("a", href=True) for c in tr.find_all(["th", "td"]))
    ]
    data_or_header = [tr for tr in leaf_rows if len(tr.find_all(["th", "td"])) >= 3] or leaf_rows
    table_lines: List[str] = []
    for idx, tr in enumerate(data_or_header[max(0, row_offset) : max(0, row_offset) + max_rows], start=max(0, row_offset) + 1):
        cells = [re.sub(r"\s+", " ", c.get_text(" ", strip=True))[:110] for c in tr.find_all(["th", "td"]) if c.get_text(" ", strip=True)][:8]
        tags = [t for t in (_reg(a) for a in tr.find_all("a", href=True)[:3]) if t]
        if cells or tags:
            table_lines.append((f"R{idx}: {' | '.join(cells)}" + (f" [{', '.join(tags)}]" if tags else ""))[:380])
    if len(links) < 10:
        for a in soup.find_all("a", href=True):
            if len(a.get_text(" ", strip=True)) >= 6:
                _reg(a)
            if len(links) >= 40:
                break

    title_txt = re.sub(r"\s+", " ", soup.title.get_text(" ", strip=True))[:160] if soup.title else ""
    body = "\n".join([
        "<untrusted_web_content>",
        f"PAGE_URL: {base_url}",
        f"PAGE_TITLE: {title_txt}",
        f"TOTAL_TABLE_ROWS: {len(data_or_header)} (showing slice offset={row_offset}, count={len(table_lines)})",
        f"SEARCH_CONTROLS: {', '.join(searches) or 'none'}",
        f"PAGINATION_CONTROLS: {' ; '.join(pagers) or 'none'}",
        "", "TABLE_ROWS:", *(table_lines or ["(none)"]),
        "", "INDEXED_LINKS:", *(links[:45] or ["(none)"]),
    ])
    closing = "\n</untrusted_web_content>"
    if len(body) > max(512, max_chars - len(closing) - 32):
        body = body[: max(512, max_chars - len(closing) - 32)] + "\n...[TRUNCATED_TO_BUDGET]"
    return body + closing


def _looks_disabled_pager(tag: Any) -> bool:
    cls_str = " ".join(str(c) for c in (tag.get("class") or [])).lower()
    if "disabled" in cls_str or str(tag.get("aria-disabled") or "").lower() == "true":
        return True
    parent = tag.parent
    if parent is not None:
        p_cls = " ".join(str(c) for c in (parent.get("class") or [])).lower()
        if "disabled" in p_cls:
            return True
    return False


def find_next_page_url(
    html: str,
    *,
    base_url: str,
    allowed_domains: Optional[Set[str]] = None,
) -> Optional[str]:
    """Detects a clean bounded next-page pagination link while ignoring disabled controls and out-of-scope hosts."""
    soup = BeautifulSoup(html or "", "html.parser")
    rel_next = soup.find(["link", "a"], attrs={"rel": lambda v: v and ("next" in v if isinstance(v, list) else str(v).lower() == "next")}, href=True)
    if rel_next is not None and not _looks_disabled_pager(rel_next):
        candidate = safe_url(str(rel_next["href"]), base_url, allowed_domains)
        if candidate and candidate != base_url:
            return candidate

    for a in soup.find_all("a", href=True):
        if _looks_disabled_pager(a):
            continue
        txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        aria = str(a.get("aria-label") or "").strip()
        title_attr = str(a.get("title") or "").strip()
        is_next_label = bool(
            re.fullmatch(r"(?:next|next\s*page|›|»|>)", txt, re.I)
            or re.search(r"\bnext(?:\s+page)?\b", f"{aria} {title_attr}", re.I)
        )
        if not is_next_label:
            continue
        candidate = safe_url(str(a["href"]), base_url, allowed_domains)
        if candidate and candidate != base_url and not _NON_TENDER_URL_RE.search(candidate):
            return candidate

    # Sibling active-page pagination (e.g., <li class="active">1</li><li><a href="?page=2">2</a></li>)
    for active in soup.select("li.active, li.current, span.active, span.current, a.active"):
        cur_txt = re.sub(r"\s+", " ", active.get_text(" ", strip=True)).strip()
        if not cur_txt.isdigit():
            continue
        target_num = str(int(cur_txt) + 1)
        nxt = active.find_next_sibling(["li", "a", "span"])
        if nxt is None:
            continue
        anchor = nxt if nxt.name == "a" else nxt.find("a", href=True)
        if anchor is not None and anchor.get("href") and not _looks_disabled_pager(anchor):
            lbl = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True)).strip()
            if lbl == target_num:
                candidate = safe_url(str(anchor["href"]), base_url, allowed_domains)
                if candidate and candidate != base_url and not _NON_TENDER_URL_RE.search(candidate):
                    return candidate
    return None


def extract_listings_from_json(
    payload: Any,
    *,
    portal_id: str,
    base_url: str,
    allowed_domains: Optional[Set[str]] = None,
) -> List[ScrapedListing]:
    """Normalizes structured XHR/JSON procurement API feeds into safe `ScrapedListing` items."""
    rows: List[Dict[str, Any]] = []
    if isinstance(payload, list):
        rows = [x for x in payload if isinstance(x, dict)]
    elif isinstance(payload, dict):
        for key in ("tenders", "items", "results", "data", "records", "notices"):
            cand = payload.get(key)
            if isinstance(cand, list):
                rows = [x for x in cand if isinstance(x, dict)]
                break

    listings: List[ScrapedListing] = []
    seen: Set[Tuple[str, str]] = set()
    for row in rows:
        raw_title = str(
            row.get("title") or row.get("tender_title") or row.get("name") or row.get("subject") or ""
        ).strip()
        raw_url = str(
            row.get("detail_url") or row.get("url") or row.get("link") or row.get("href") or ""
        ).strip()
        detail_url = safe_url(raw_url, base_url, allowed_domains)
        if not raw_title or not detail_url:
            continue
        title = _clean_extracted_title(raw_title)[:300]
        if (title.lower(), detail_url) in seen:
            continue
        seen.add((title.lower(), detail_url))
        atts: List[str] = []
        raw_atts = row.get("attachment_urls") or row.get("attachments") or row.get("documents") or []
        if isinstance(raw_atts, list):
            for att_entry in raw_atts:
                u = att_entry.get("url") if isinstance(att_entry, dict) else att_entry
                if u:
                    safe_att = safe_url(str(u), base_url, allowed_domains)
                    if safe_att and safe_att not in atts:
                        atts.append(safe_att)
        listings.append(
            ScrapedListing(
                portal_id=portal_id,
                tender_ref=str(row.get("tender_ref") or row.get("reference") or row.get("ref_no") or "")[:80],
                title=title,
                organization=str(row.get("organization") or row.get("agency") or row.get("department") or "")[:200],
                category=str(row.get("category") or row.get("type") or "")[:120],
                published_date=str(row.get("published_date") or row.get("publish_date") or "") or None,
                deadline=str(row.get("deadline") or row.get("closing_date") or row.get("close_date") or "") or None,
                summary=str(row.get("summary") or row.get("description") or "")[:500],
                detail_url=detail_url,
                attachment_urls=atts,
            )
        )
    return listings


def _fetch_with_optional_auth(
    url: str,
    source: PortalSource,
    crawl_cfg: Dict[str, Any],
    *,
    root_dir: Optional[Path | str] = None,
    allowed_domains: Optional[Set[str]] = None,
    http_client: Optional[httpx.Client] = None,
    playwright_fetch_fn: Optional[Callable[..., Tuple[str, int, str]]] = None,
    resolve_dns: bool = False,
    dictionaries: Optional[DiscoveryDictionaries] = None,
    auth_adapter_fn: Optional[Any] = None,
) -> Tuple[str, int, str, str, Optional[Tuple[SourceFetchStatus, str]]]:
    """Fetches a URL safely, handling isolated private sessions, expiry detection, and single bounded re-auth."""
    active_chain = crawl_cfg.get("fetcher_chain") if source.fetch_method != "httpx" else ["httpx"]
    extra_headers, state_path = (
        get_portal_auth_headers_and_state(root_dir, source)
        if (root_dir is not None and source.auth_mode != AuthMode.PUBLIC)
        else (None, None)
    )
    if root_dir is not None and source.auth_mode == AuthMode.CREDENTIALS and not extra_headers and not state_path:
        auth_res = authenticate_portal_session(
            root_dir,
            source,
            allowed_domains=allowed_domains,
            resolve_dns=resolve_dns,
            timeout_ms=int(crawl_cfg.get("page_timeout_ms", 25000)),
            adapter_fn=auth_adapter_fn,
        )
        if auth_res.get("status") != "active":
            safe_reason = redact_secrets(str(auth_res.get("reason") or "Authentication required."), root_dir=root_dir)
            return "", 401, url, source.fetch_method, (SourceFetchStatus.AUTH_REQUIRED, safe_reason)
        extra_headers, state_path = get_portal_auth_headers_and_state(root_dir, source)

    def _call_fetch(hdrs: Optional[Dict[str, str]], st_path: Optional[str]) -> Tuple[str, int, str, str, Optional[Tuple[SourceFetchStatus, str]]]:
        return fetch_html_resilient(
            url,
            fetch_method=source.fetch_method,
            fetcher_chain=active_chain,
            allowed_domains=allowed_domains,
            timeout_ms=int(crawl_cfg.get("page_timeout_ms", 25000)),
            http_timeout=float(crawl_cfg.get("http_timeout_seconds", 20.0)),
            block_heavy_assets=bool(crawl_cfg.get("block_heavy_browser_assets", True)),
            http_client=http_client,
            playwright_fetch_fn=playwright_fetch_fn,
            resolve_dns=resolve_dns,
            dictionaries=dictionaries,
            max_retries=int(crawl_cfg.get("max_retries", 1)),
            backoff_base_seconds=float(crawl_cfg.get("backoff_base_seconds", 0.5) if (http_client is None and playwright_fetch_fn is None) else 0.0),
            request_delay_seconds=float(crawl_cfg.get("request_delay_seconds", 0.0) or 0.0),
            max_domain_concurrency=int(crawl_cfg.get("max_domain_concurrency", 2) or 2),
            storage_state_path=st_path,
            extra_headers=hdrs,
        )

    html, code, final_url, method, blocked = _call_fetch(extra_headers, state_path)
    if (
        blocked is not None
        and blocked[0] == SourceFetchStatus.AUTH_REQUIRED
        and root_dir is not None
        and source.auth_mode != AuthMode.PUBLIC
    ):
        # Detect CAPTCHA/MFA vs expired session; never bypass CAPTCHA/MFA
        low_body = (html or "")[:8000].lower()
        if any(tok in low_body for tok in ("g-recaptcha", "hcaptcha", "cf-turnstile", "verify you are human", "two-factor", "mfa", "one-time password")):
            mark_session_status(root_dir, source.portal_id, "requires_user_verification", blocked[1])
            return html, code, final_url, method, (SourceFetchStatus.AUTH_REQUIRED, redact_secrets(blocked[1], root_dir=root_dir))
        mark_session_status(root_dir, source.portal_id, "expired", "Session expired; attempting single re-authentication.")
        reauth = authenticate_portal_session(
            root_dir,
            source,
            allowed_domains=allowed_domains,
            resolve_dns=resolve_dns,
            timeout_ms=int(crawl_cfg.get("page_timeout_ms", 25000)),
            adapter_fn=auth_adapter_fn,
        )
        if reauth.get("status") == "active":
            new_hdrs, new_state = get_portal_auth_headers_and_state(root_dir, source)
            return _call_fetch(new_hdrs, new_state)
        safe_reason = redact_secrets(str(reauth.get("reason") or blocked[1]), root_dir=root_dir)
        return html, code, final_url, method, (SourceFetchStatus.AUTH_REQUIRED, safe_reason)

    if blocked is not None and root_dir is not None:
        return html, code, final_url, method, (blocked[0], redact_secrets(blocked[1], root_dir=root_dir))
    return html, code, final_url, method, blocked


def scrape_portal_listings(
    source: PortalSource,
    cfg: Optional[Dict[str, Any]] = None,
    *,
    http_client: Optional[httpx.Client] = None,
    playwright_fetch_fn: Optional[Callable[..., Tuple[str, int, str]]] = None,
    resolve_dns: bool = False,
    dictionaries: Optional[DiscoveryDictionaries] = None,
    max_pages: Optional[int] = None,
    snapshot_cb: Optional[Callable[[str, str, str, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    root_dir: Optional[Path | str] = None,
    auth_adapter_fn: Optional[Any] = None,
) -> Tuple[List[ScrapedListing], SourceFetchStatus, str, str]:
    """Fetches up to `max_pages` portal pagination pages via `fetcher_chain` with loop guards and optional HTML snapshots."""
    crawl_cfg = (cfg or {}).get("crawling", {})
    scout_cfg = (cfg or {}).get("agent_scout", {})
    allowed = allowed_domain_set(source)
    page_limit = max(1, min(int(max_pages or source.max_pages or scout_cfg.get("max_pages_per_portal", 5) or 5), 50))
    dl_exts, _, _, _ = _ext_dict_sets(dictionaries)

    current_url: Optional[str] = source.source_url
    visited_urls: Set[str] = set()
    seen_hashes: Set[str] = set()
    seen_keys: Set[Tuple[str, str]] = set()
    all_items: List[ScrapedListing] = []
    last_method = source.fetch_method

    for page_idx in range(page_limit):
        if not current_url or current_url in visited_urls:
            break
        if cancel_check is not None and cancel_check():
            break
        visited_urls.add(current_url)

        html, code, final_url, method, blocked = _fetch_with_optional_auth(
            current_url,
            source,
            crawl_cfg,
            root_dir=root_dir,
            allowed_domains=allowed,
            http_client=http_client,
            playwright_fetch_fn=playwright_fetch_fn,
            resolve_dns=resolve_dns,
            dictionaries=dictionaries,
            auth_adapter_fn=auth_adapter_fn,
        )
        last_method = method
        if blocked is not None:
            if page_idx == 0:
                return [], blocked[0], method, blocked[1]
            break
        if not (html or "").strip():
            break

        page_hash = hashlib.sha256(html.encode("utf-8", errors="replace")).hexdigest()
        if page_hash in seen_hashes:
            break
        seen_hashes.add(page_hash)
        if final_url:
            visited_urls.add(final_url)

        if snapshot_cb is not None:
            snapshot_cb(current_url, final_url or current_url, html, int(code or 200), method)

        page_items = extract_listings_from_html(
            html,
            portal_id=source.portal_id,
            base_url=final_url or current_url,
            allowed_domains=allowed,
            dictionaries=dictionaries,
        )
        added_this_page = 0
        for item in page_items:
            dedup = (item.title.lower(), item.detail_url)
            if dedup not in seen_keys:
                seen_keys.add(dedup)
                all_items.append(item)
                added_this_page += 1
        if page_idx > 0 and added_this_page == 0:
            break

        next_url = find_next_page_url(html, base_url=final_url or current_url, allowed_domains=allowed)
        if not next_url or next_url in visited_urls or (dl_exts and any(urlparse(next_url).path.lower().endswith(e) for e in dl_exts)):
            break
        current_url = next_url

    return all_items, (SourceFetchStatus.OK if all_items else SourceFetchStatus.NO_ACTIVE), last_method, ""


def enrich_incomplete_listings(
    listings: List[ScrapedListing],
    source: PortalSource,
    cfg: Optional[Dict[str, Any]] = None,
    *,
    http_client: Optional[httpx.Client] = None,
    playwright_fetch_fn: Optional[Callable[..., Tuple[str, int, str]]] = None,
    resolve_dns: bool = False,
    dictionaries: Optional[DiscoveryDictionaries] = None,
    snapshot_cb: Optional[Callable[[str, str, str, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    root_dir: Optional[Path | str] = None,
    auth_adapter_fn: Optional[Any] = None,
    skip_detail_urls: Optional[Set[str]] = None,
) -> int:
    """Selectively fetches detail pages ONLY for non-excluded listings missing key metadata or attachments."""
    crawl_cfg = (cfg or {}).get("crawling", {})
    scout_cfg = (cfg or {}).get("agent_scout", {})
    if not bool(crawl_cfg.get("detail_enrichment_enabled", scout_cfg.get("detail_enrichment_enabled", True))):
        return 0
    max_fetches = max(0, int(crawl_cfg.get("max_detail_fetches", scout_cfg.get("max_detail_fetches", 15)) or 0))
    if max_fetches <= 0 or not listings:
        return 0
    delay_s = max(0.0, float(crawl_cfg.get("detail_enrichment_delay_seconds", scout_cfg.get("detail_enrichment_delay_seconds", 0.75)) or 0.0))

    from engines.discovery.core.filters import evaluate_domain_relevance
    from engines.discovery.core.schemas import DomainFilterStatus

    dl_exts, _, _, _ = _ext_dict_sets(dictionaries)
    allowed = allowed_domain_set(source)
    candidates: List[ScrapedListing] = []
    for item in listings:
        if len(candidates) >= max_fetches:
            break
        if skip_detail_urls and item.detail_url in skip_detail_urls:
            continue
        path_low = urlparse(item.detail_url or "").path.lower()
        if not item.detail_url or any(path_low.endswith(ext) for ext in dl_exts):
            continue
        needs_meta = (
            not (item.deadline or "").strip()
            or not (item.organization or "").strip()
            or len((item.summary or "").strip()) < 40
            or not item.attachment_urls
        )
        if not needs_meta:
            continue
        verdict = evaluate_domain_relevance(item, dictionaries=dictionaries)
        if verdict.status == DomainFilterStatus.IGNORED_OUT_OF_DOMAIN:
            continue
        candidates.append(item)

    if not candidates:
        return 0

    configured_workers = int(crawl_cfg.get("max_detail_workers", scout_cfg.get("max_detail_workers", 4)) or 4)
    workers = max(1, min(configured_workers, len(candidates), 8))
    snap_lock = threading.Lock()
    rate_lock = threading.Lock()
    last_hit = [0.0]

    def _enrich_one(item: ScrapedListing) -> int:
        if cancel_check is not None and cancel_check():
            return 0
        if delay_s > 0.0:
            wait_s = 0.0
            with rate_lock:
                now = time.monotonic()
                if last_hit[0] > 0.0 and (now - last_hit[0]) < delay_s:
                    wait_s = delay_s - (now - last_hit[0])
                    last_hit[0] = now + wait_s
                else:
                    last_hit[0] = now
            if wait_s > 0.0:
                time.sleep(wait_s)
        if cancel_check is not None and cancel_check():
            return 0

        html, code, final_url, method, blocked = _fetch_with_optional_auth(
            item.detail_url,
            source,
            crawl_cfg,
            root_dir=root_dir,
            allowed_domains=allowed,
            http_client=http_client,
            playwright_fetch_fn=playwright_fetch_fn,
            resolve_dns=resolve_dns,
            dictionaries=dictionaries,
            auth_adapter_fn=auth_adapter_fn,
        )
        if blocked is not None or not (html or "").strip():
            return 1
        target_url = final_url or item.detail_url
        if snapshot_cb is not None:
            with snap_lock:
                snapshot_cb(item.detail_url, target_url, html, int(code or 200), method)

        soup = _strip_layout_chrome(BeautifulSoup(html, "html.parser"))
        for tag in soup.find_all(["script", "style", "noscript", "svg"]):
            tag.decompose()
        detail_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
        if len((item.summary or "").strip()) < 40 and detail_text:
            item.summary = html_lib.unescape(detail_text)[:500]
        lbl_pub, lbl_ddl, _ = _extract_labeled_dates(detail_text)
        if not (item.published_date or "").strip() and lbl_pub:
            item.published_date = lbl_pub
        if not (item.deadline or "").strip() and lbl_ddl:
            item.deadline = lbl_ddl
            item.date_confidence = "extracted"
            item.date_source = "detail_labeled_text"
        if not (item.tender_ref or "").strip() or re.match(r"^(?:Non-?Consultancy|November|Notice|Tender\s+(?:for|Notice))$", (item.tender_ref or "").strip(), re.I):
            m_ref_detail = _REF_RE.search(detail_text)
            if m_ref_detail:
                item.tender_ref = html_lib.unescape(m_ref_detail.group(0).strip())[:80]
        if not (item.organization or "").strip() and detail_text:
            m_org = re.search(
                r"(?:organization|procuring\s+agency|department|ministry)\s*[:\-]\s*([^|;\n]{3,140})",
                detail_text,
                re.I,
            ) or re.search(
                r"\bThe\s+([A-Z][A-Za-z0-9&().,\s/-]{4,100}?)\s+(?:has\s+reserved\s+Funds|invites\s+(?:electronic\s+|sealed\s+)?[Bb]ids)\b",
                detail_text,
            )
            if m_org:
                item.organization = html_lib.unescape(m_org.group(1).strip())[:200]
        extra_atts = extract_attachment_urls_from_html(
            html,
            base_url=target_url,
            allowed_domains=allowed,
            dictionaries=dictionaries,
        )
        for att in extra_atts:
            if att not in item.attachment_urls:
                item.attachment_urls.append(att)
        return 1

    fetched = 0
    if workers == 1:
        for item in candidates:
            if cancel_check is not None and cancel_check():
                break
            fetched += _enrich_one(item)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_enrich_one, item) for item in candidates]
            for fut in as_completed(futs):
                fetched += fut.result()

    return fetched
