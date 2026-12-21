"""Exact RFP citations: the clause number, heading and page a requirement (or passage) comes from.

Requirements only record a page ("p.28") or Gate 1's loose "Page 8 / Section 2.3.2". The writer needs the reference the
client will recognise, so code (never the AI) resolves it from the RFP text:

    "§2.3.2 Text-to-Speech (TTS), p.8"     a numbered clause
    "Scope of Work, p.37"                  an unnumbered heading (RFPs without clause numbers)
    "p.28"                                 no heading found before the quote

A requirement's position is where its verbatim quote occurs; its heading is the nearest heading line before that."""

from __future__ import annotations

import bisect
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

NUMBERED = re.compile(r"^(?:#{1,6}\s*)?(?:\*\*)?(?:section|clause|article)?\s*(\d{1,2}(?:\.\d{1,3}){0,4})\.?\)?\s+(.{2,90}?)(?:\*\*)?$", re.I)
MARKDOWN = re.compile(r"^#{1,6}\s+(.{2,90})$")
BOLD = re.compile(r"^\*\*([^*]{3,80})\*\*:?$")
THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
PAGE_NUM = re.compile(r"(?:p\.|page\s*)(\d+)", re.I)
CLAUSE_NUM = re.compile(r"\b\d{1,2}(?:\.\d{1,3}){1,4}\b")
_STOP = {"with", "from", "that", "this", "shall", "must", "will", "should", "have", "been", "their", "which", "where", "within",
         "into", "such", "each", "other", "than", "also", "provide", "required", "requirement", "support", "bidder", "vendor"}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w%.]+", " ", (text or "").lower())).strip()


def _title_like(title: str) -> bool:
    """Headings are short and mostly capitalised ("Minimum Performance Benchmarks"); clause sentences are not."""
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'&-]*", title) if len(w) > 3]
    if len(title.split()) > 12:
        return False
    return not words or sum(w[0].isupper() for w in words) / len(words) >= 0.5


def _heading(line: str) -> Optional[Tuple[str, str]]:
    """(clause number or "", title) when the line is a heading, else None."""
    s = line.strip()
    if not s or len(s) > 100 or "...." in s or "…" in s or s.lower().startswith(("# source document", "### [page")):
        return None
    m = NUMBERED.match(s)
    if m:
        number, title = m.group(1), m.group(2).strip(" *:#")
        depth_ok = "." in number or (len(title) <= 60 and ":" not in title and not title.endswith((".", ",", ";")))
        if title[:1].isupper() and depth_ok and not re.fullmatch(r"[\d.,%\s]+", title):
            return number, title if _title_like(title) else ""  # a numbered sentence: cite the clause number only
        return None
    m = MARKDOWN.match(s) or BOLD.match(s)
    if m:
        title = m.group(1).strip(" *:#")
        return ("", title) if len(title.split()) <= 12 and not title.endswith(".") else None
    letters = re.sub(r"[^A-Za-z]", "", s)
    if 2 <= len(s.split()) <= 8 and len(letters) >= 6 and letters.isupper() and not s.endswith("."):
        return "", s.strip(" :*#")
    return None


class Citations:
    """Built once per RFP package; resolves requirements and passages to their clause, heading and page."""

    def __init__(self, package: Dict[str, Any]) -> None:
        self.pages: List[Dict[str, Any]] = []
        self.headings: List[Tuple[int, int, str, str]] = []  # (page index, line index, number, title) in reading order
        for p_idx, page in enumerate(package.get("pages") or []):
            lines = THINK.sub("", page.get("text") or "").splitlines()
            norm_lines = [_norm(line) for line in lines]
            starts, offset = [], 0
            for n in norm_lines:
                starts.append(offset)
                offset += len(n) + 1
            self.pages.append({"label": page.get("label") or f"p.{p_idx + 1}", "joined": " ".join(norm_lines),
                               "starts": starts})
            for l_idx, line in enumerate(lines):
                found = _heading(line)
                if found:
                    self.headings.append((p_idx, l_idx, found[0], found[1]))
        self._keys = [(h[0], h[1]) for h in self.headings]

    # ---------------------------------------------------------------- locating text

    def _locate(self, text: str, hint_pages: List[str]) -> Optional[Tuple[int, int]]:
        needle = _norm(text)[:80]
        if len(needle) < 12:
            return None
        order = sorted(range(len(self.pages)), key=lambda i: self.pages[i]["label"] not in hint_pages)
        for p_idx in order:
            pos = self.pages[p_idx]["joined"].find(needle)
            if pos >= 0:
                return p_idx, max(0, bisect.bisect_right(self.pages[p_idx]["starts"], pos) - 1)
        return None

    def _heading_before(self, p_idx: int, l_idx: int, numbered_only: bool = False) -> Optional[Tuple[int, int, str, str]]:
        i = bisect.bisect_right(self._keys, (p_idx, l_idx)) - 1
        while i >= 0:
            if not numbered_only or self.headings[i][2]:
                return self.headings[i]
            i -= 1
        return None

    def _by_number(self, number: str, near_page: Optional[int]) -> Optional[Tuple[int, int, str, str]]:
        """The heading with this clause number, preferring the one on/after the hinted page (skips a contents page)."""
        hits = [h for h in self.headings if h[2] == number]
        if not hits:
            return None
        if near_page is not None:
            after = [h for h in hits if h[0] >= near_page - 1]
            if after:
                return after[0]
        return hits[-1]

    # ---------------------------------------------------------------- formatting

    def _label(self, p_idx: int) -> str:
        return self.pages[p_idx]["label"]

    @staticmethod
    def _format(number: str, title: str, page: str) -> str:
        head = f"§{number} {title}".strip() if number else title.strip()
        return f"{head}, {page}" if head else page

    def _page_index(self, label: str) -> Optional[int]:
        for i, page in enumerate(self.pages):
            if page["label"] == label:
                return i
        m = PAGE_NUM.search(label or "")
        if m:
            target = f"p.{m.group(1)}"
            for i, page in enumerate(self.pages):  # labels may carry the file: "tender.pdf p.12"
                if page["label"] == target or page["label"].endswith(" " + target):
                    return i
        return None

    def _best_on_page(self, p_idx: int, text: str) -> Optional[str]:
        """Citation for the line on a page sharing the most words with the requirement (at least three)."""
        wanted = {w for w in _norm(text).split() if len(w) > 3}
        if not wanted:
            return None
        joined, starts = self.pages[p_idx]["joined"], self.pages[p_idx]["starts"]
        best, best_line = 0, None
        for i, start in enumerate(starts):
            end = starts[i + 1] - 1 if i + 1 < len(starts) else len(joined)
            score = len(wanted & set(joined[start:end].split()))
            if score > best:
                best, best_line = score, i
        if best < 3 or best_line is None:
            return None
        heading = self._heading_before(p_idx, best_line)
        return self._format(heading[2], heading[3], self._label(p_idx)) if heading else None

    def best_match(self, text: str) -> Optional[str]:
        """Citation for the RFP line (with the line after it) that best matches a short requirement text, or None when
        no line shares enough of its words to be the same obligation."""
        wanted = {w for w in _norm(text).split() if len(w) > 3 and w not in _STOP}
        if len(wanted) < 2:
            return None
        need = max(2, -(-len(wanted) * 6 // 10)) if len(wanted) <= 6 else max(4, -(-len(wanted) * 4 // 10))
        best = (0, None, None)
        for p_idx, page in enumerate(self.pages):
            joined, starts = page["joined"], page["starts"]
            for i, start in enumerate(starts):
                end = starts[i + 2] - 1 if i + 2 < len(starts) else len(joined)  # this line and the next (wrapped text)
                score = len(wanted & set(joined[start:end].split()))
                if score > best[0]:
                    best = (score, p_idx, i)
        if best[0] < need or best[1] is None:
            return None
        heading = self._heading_before(best[1], best[2])
        return self._format(heading[2], heading[3], self._label(best[1])) if heading else self._label(best[1])

    # ---------------------------------------------------------------- public

    def for_passage(self, page_label: str, text: str) -> str:
        """Citation for an RFP passage (the heading in force at the start of the passage)."""
        located = self._locate(text, [page_label])
        if not located:
            return page_label
        heading = self._heading_before(*located)
        return self._format(heading[2], heading[3], self._label(located[0])) if heading else self._label(located[0])

    def for_requirement(self, req: Dict[str, Any]) -> str:
        pages = [str(p) for p in req.get("pages") or [] if p]
        if req.get("quote"):
            located = self._locate(str(req["quote"]), pages)
            if located:
                heading = self._heading_before(*located)
                page = self._label(located[0])
                return self._format(heading[2], heading[3], page) if heading else page
        # Gate 1 citations: "Page 8-9 / Section 2.3.1, 2.4.1" or "Page 31 / Eligibility Criteria"
        cites: List[str] = []
        for raw in (part for p in pages for part in p.split(";")):
            page_part, _, rest = raw.partition("/")
            page_no = PAGE_NUM.search(page_part) or PAGE_NUM.search(raw)
            page_label = f"p.{page_no.group(1)}" if page_no else ""
            p_idx = self._page_index(page_label) if page_label else None
            if p_idx is not None:
                page_label = self._label(p_idx)
            numbers = CLAUSE_NUM.findall(rest or "")
            for number in numbers:
                heading = self._by_number(number, p_idx)
                cites.append(self._format(number, heading[3] if heading else "",
                                          self._label(heading[0]) if heading else page_label))
            if numbers:
                continue
            title = re.sub(r"^\s*(section|clause)\s*", "", rest or "", flags=re.I).strip(" ,;")
            if title:
                cites.append(self._format("", title, page_label))
            elif p_idx is not None:  # a page only: the heading over the line that best matches the requirement
                cites.append(self._best_on_page(p_idx, str(req.get("text") or "")) or page_label)
            elif page_label:
                cites.append(page_label)
        if not cites and req.get("text"):  # last resort: the requirement text itself may be verbatim
            located = self._locate(str(req["text"]), pages)
            if located:
                heading = self._heading_before(*located)
                if heading:
                    cites.append(self._format(heading[2], heading[3], self._label(located[0])))
        return "; ".join(dict.fromkeys(c for c in cites if c)) or ", ".join(pages)

    def all(self, requirements: List[Dict[str, Any]]) -> Dict[str, str]:
        return {r["id"]: self.for_requirement(r) for r in requirements}


REQ_ID = re.compile(r"\b((?:REQ-[A-Z]?|RQ-)\d+)\b(?!\s*\()")
REQ_ID_ANY = re.compile(r"\b(?:REQ-[A-Z]?|RQ-)\d+\b")  # internal requirement ids: REQ-M01, REQ-D04, REQ-12, RQ-3
SECTION_REF = re.compile(r"§\s*(\d+(?:\.\d+)*)?")
INTERNAL_PROSE = re.compile(r"\b(?:(?:as )?(?:per|in|from) (?:the |our )?(?:brief|key decisions?|win themes?|bid team inputs?)"
                            r"|headline commitments in the brief|our win themes?)\b", re.I)
INTERNAL_SOURCES = {"brief", "the brief", "plan", "decision", "headline commitment", "headline commitments", "win theme",
                    "win themes", "bid team inputs", "bid team input", "company evidence", "inputs"}


_DASH = "-\u2010\u2011\u2012\u2013\u2014"
# a requirement id and the bracket right after it (one level of nested brackets: "§2.3.2 Text-to-Speech (TTS), p.8")
_ID_AND_NOTE = re.compile(r"\b((?:REQ-[A-Z]?|RQ-)\d+)\b(\s*\((?:[^()\n]|\([^()\n]*\))*\))?")
# bracket text that is a citation (a clause sign or a page), as opposed to a note such as "(mandatory)"
_CITE_LIKE = re.compile(rf"§|\bpp?\.\s*(?:\d|[{_DASH}?]|$)|\bpages?\s+\d", re.I)
# a citation the AI made up: "§" followed by words instead of a clause number, or a page with no number ("p.-")
_BROKEN_NOTE = re.compile(rf"\s*\((?:§\s*[^\d\s()][^()\n]*|[^()\n]*,\s*pp?\.\s*[{_DASH}?]?\s*)\)")


def is_broken_cite(text: str) -> bool:
    """True for an empty or made-up citation: "§Technical Requirement – ..., p.-", "§ —", "p.?"."""
    value = (text or "").strip()
    if not value or value.lower() in {"-", "—", "n/a", "tbd"}:
        return True
    if re.match(r"§\s*(?!\d)", value):
        return True
    return bool(re.search(rf"\bpp?\.\s*[{_DASH}?]?\s*$", value))


def cite_requirement_ids(markdown: str, cites: Dict[str, str]) -> str:
    """Every requirement id carries its exact RFP citation, resolved by code from the RFP, never the AI's wording:
    "REQ-D04" -> "REQ-D04 (§2.4.1 ..., p.9)"; a citation the AI wrote after an id ("REQ-D02 (§Technical Requirement – ...,
    p.-)") is replaced by the resolved one; made-up citations left elsewhere are removed. Lines that already carry the
    citation (e.g. a table row with an RFP reference column) get no second copy; other notes ("(mandatory)") are kept."""
    out = []
    for line in (markdown or "").splitlines():
        def fix(match: "re.Match[str]") -> str:
            rid, note = match.group(1), match.group(2)
            cite = cites.get(rid)
            if note:
                inner = note.strip()[1:-1]
                if not _CITE_LIKE.search(inner):
                    return match.group(0)  # a note, not a citation
                if cite:
                    return f"{rid} ({cite})"
                return rid if is_broken_cite(inner) else match.group(0)
            return f"{rid} ({cite})" if cite and cite not in line else rid
        out.append(_BROKEN_NOTE.sub("", _ID_AND_NOTE.sub(fix, line)))
    return "\n".join(out)


_ID = r"(?:REQ-[A-Z]?|RQ-)\d+"
_NOTE = r"(?:\s*\((?:[^()\n]|\([^()\n]*\))*\))"
_JOIN = r"(?:\s*(?:,|;|/|&|\band\b|\bor\b)\s*)"
# a run of requirement ids, each with an optional bracket ("REQ-D02 (…) and REQ-D09 (…)"), with any "the requirement"
# words in front of it
_ID_RUN = re.compile(rf"(?P<lead>\b(?:the\s+)?(?:RFP\s+)?requirements?\s+)?\b(?P<run>{_ID}\b{_NOTE}?(?:{_JOIN}{_ID}\b{_NOTE}?)*)",
                     re.I)
_SENTENCE_START = re.compile(r"(?:^\s*|[.!?:]\s*|^\s*(?:[-*+]|\d+[.)]|#+|>)\s*|\|\s*)$")


def requirement_ids_to_references(markdown: str, cites: Dict[str, str]) -> str:
    """Client-facing text never shows internal requirement ids (REQ-D02): each run of ids becomes the RFP's own reference,
    resolved by code. Prose: "satisfying REQ-D02 (…) and REQ-D09 (…)" -> "satisfying the RFP requirement (Scope of Work,
    p.1)"; a table cell: "REQ-D02" -> "RFP Scope of Work, p.1", or nothing when the row already shows that reference.
    Made-up citations left in the text ("(§Technical Requirement – …, p.-)") are removed."""
    out = []
    for line in (markdown or "").splitlines():
        is_row = line.lstrip().startswith("|")

        def swap(match: "re.Match[str]") -> str:
            ids = re.findall(_ID, match.group("run"), re.I)
            refs = list(dict.fromkeys(cites[i.upper()] for i in ids if cites.get(i.upper())))
            rest = line[:match.start()] + line[match.end():]
            if is_row:
                if not refs or all(r in rest for r in refs):
                    return ""
                return "RFP " + "; ".join(refs)
            if not refs:
                return "the requirement" if match.group("lead") else ""
            phrase = f"the RFP requirement{'s' if len(refs) > 1 else ''} ({'; '.join(refs)})"
            return phrase[0].upper() + phrase[1:] if _SENTENCE_START.search(line[:match.start()]) else phrase

        text = _BROKEN_NOTE.sub("", _ID_RUN.sub(swap, line))
        if text != line:
            text = re.sub(r"(the RFP requirements? \([^()]*\))(?:\s*(?:,|;|and)\s*\1)+", r"\1", text)  # repeated
            text = re.sub(r"\(\s*\)|\[\s*\]", "", text)
            text = re.sub(r"[ \t]{2,}", " ", text)
            text = re.sub(r"\s+([,.;:)])", r"\1", text)
            if is_row:
                text = re.sub(r"\|\s*[\u2013\u2014:-]\s+", "| ", text)  # "| – Integration hub" after the id went
        out.append(text)
    return "\n".join(out)


def clean_brief(value: Any, cites: Dict[str, str], resolve: Optional[Callable[[str], Optional[str]]] = None) -> Any:
    """The plan's brief with code-resolved citations: every requirement id in its text carries its exact citation, and
    a headline commitment's "rfp_reference" comes from its requirement ids, else from the RFP line that matches its
    requirement (`resolve`), else "Our proposal". A reference the AI wrote is kept only when it is one this RFP has."""
    if isinstance(value, str):
        return cite_requirement_ids(value, cites)
    if isinstance(value, list):
        return [clean_brief(v, cites, resolve) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: clean_brief(v, cites, resolve) for k, v in value.items()}
    if "rfp_reference" in value:
        given = str(value.get("rfp_reference") or "")
        ids = [i for i in dict.fromkeys(list(value.get("requirement_ids") or []) + REQ_ID_ANY.findall(given)) if cites.get(i)]
        if ids:
            out["rfp_reference"] = "; ".join(dict.fromkeys(cites[i] for i in ids))
        elif given.strip() in set(cites.values()) or given.strip().lower() == "our proposal":
            out["rfp_reference"] = given.strip()
        else:
            out["rfp_reference"] = (resolve(str(value.get("requirement") or "")) if resolve else None) or "Our proposal"
    return out


def citation_problems(markdown: str, known_numbers: set) -> Dict[str, List[str]]:
    """Clause references that are empty or not clauses of this RFP, and table cells naming internal material as a source."""
    empty, unknown, internal = [], [], []
    for match in SECTION_REF.finditer(markdown or ""):
        number = match.group(1)
        if not number:
            empty.append(markdown[match.start():match.start() + 6].strip())
        elif number not in known_numbers:
            unknown.append(f"§{number}")
    for phrase in INTERNAL_PROSE.findall(markdown or ""):
        internal.append(phrase.strip())
    for line in (markdown or "").splitlines():
        if line.strip().startswith("|"):
            for cell in line.strip().strip("|").split("|"):
                parts = [p.strip().lower() for p in cell.split("/") if p.strip()]
                if parts and all(p in INTERNAL_SOURCES for p in parts):
                    internal.append(cell.strip())
    return {"empty": sorted(set(empty)), "unknown": sorted(set(unknown)), "internal": sorted(set(internal))}


def known_clause_numbers(package: Dict[str, Any], cites: Optional[Dict[str, str]] = None) -> set:
    """Clause numbers that exist in this RFP: its numbered headings plus those in the requirement citations."""
    numbers = {h[2] for h in Citations(package).headings if h[2]}
    for cite in (cites or {}).values():
        numbers |= set(re.findall(r"§(\d+(?:\.\d+)*)", cite))
    return numbers


def requirement_citations(package: Dict[str, Any]) -> Dict[str, str]:
    """{requirement id: citation}; a citation the bid team edited by hand ("cite" on the requirement) wins."""
    citations = Citations(package)
    return {r["id"]: str(r.get("cite") or "").strip() or citations.for_requirement(r) for r in package.get("requirements") or []}
