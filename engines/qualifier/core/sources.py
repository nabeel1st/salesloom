"""Exact RFP sources for the Gate 1 page: what each requirement and clause says word for word, and where.

Code, never the AI, decides what the page shows as a quote:
- a quote the AI copied is shown only when it is found in the RFP text ("verified");
- otherwise the RFP line that best matches the requirement is shown ("closest match"), or nothing;
- the reference (clause, heading, page) is resolved by `engines.proposal.citations`, as in the proposals.

Also reads two facts straight from the RFP text when the report lacks them: the pre-bid meeting and whether a joint
venture / consortium may bid. And labels each Gate 1 gap with its kind (blocker, action, risk, decision)."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from engines.proposal.citations import Citations
from engines.proposal.package import split_pages
from engines.proposal.store import normalize
from server.shared.io import file_stamp

_STOP = {"the", "and", "for", "with", "that", "this", "shall", "must", "will", "are", "from", "have", "has", "any", "all",
         "its", "their", "which", "where", "such", "other", "into", "been", "bidder", "bidders", "should", "may"}
_PRE_BID = re.compile(r"\bpre[\s-]?bid\b|\bpre[\s-]?proposal (?:meeting|conference)\b", re.I)
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
# a date or time: "30-12-2026", "11:00 AM", "15 January 2027", "Jan 15", or a venue / "will be held"
_WHEN = re.compile(rf"\d{{1,2}}[:.]\d{{2}}\s*(?:am|pm|hrs)?|\d{{1,2}}[-/.]\d{{1,2}}[-/.]\d{{2,4}}|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\b"
                   rf"|\b{_MONTH}\.?\s+\d{{1,2}}\b|\b\d{{1,2}}\s*(?:am|pm)\b|\bvenue\b|\bwill be held\b", re.I)
_SECURITY = re.compile(r"\bbid security\b|\bearnest money\b|\btender security\b|\bbid bond\b|\bsecurity deposit\b|\bCDR\b", re.I)
# the forms bid security / earnest money may take, as Pakistani RFPs name them
_INSTRUMENTS = [
    ("Pay order", re.compile(r"\bpay[\s-]?orders?\b", re.I)),
    ("Banker's cheque", re.compile(r"\bbanker'?s?\s+cheq\w*|\bbank\s+cheq\w*", re.I)),
    ("Call deposit receipt (CDR)", re.compile(r"(?i:\bcall\s+deposit(?:\s+receipt)?s?\b)|\bCDR\b")),
    ("Demand draft", re.compile(r"(?i:\bdemand\s+drafts?\b)|\bD\.D\.?(?=\W)")),  # "DD" only as "D.D.", never a word
    ("Bank draft", re.compile(r"\bbank\s+drafts?\b", re.I)),
    ("Bank guarantee", re.compile(r"\bbank\s+guarantees?\b", re.I)),
    ("Bid securing declaration", re.compile(r"\bbid[\s-]securing\s+declaration\b", re.I)),
    ("Insurance guarantee", re.compile(r"\binsurance\s+guarantees?\b", re.I)),
]
_IN_FAVOUR = re.compile(r"\b(?:in\s+(?:the\s+)?favou?r\s+of|in\s+the\s+name\s+of|payable\s+to)\s+(?:the\s+)?([^.;|\n]{2,140})", re.I)
_JV = re.compile(r"\bjoint[\s-]?ventures?\b|\bconsortium\b|\bconsortia\b|\bJV\b", re.I)
_JV_NO = re.compile(r"\bnot (?:be )?(?:allowed|permitted|eligible|acceptable|accepted)\b|\bshall not\b|\bno (?:joint venture|consortium)\b"
                    r"|\bnot open to\b|\bprohibited\b", re.I)
_OBLIGATION = re.compile(r"\b(shall|must|required|mandatory|eligib\w*|disqualif\w*|reject\w*|minimum|at least|"
                         r"not less than|should (?:have|be|submit|provide))\b", re.I)
_STRONG_OBLIGATION = re.compile(r"\b(eligib\w*|mandatory|disqualif\w*|reject\w*|minimum|at least|not less than|must)\b", re.I)
NOT_STATED = "Not stated in the tender documents"
NOT_STATED_RE = re.compile(r"^\s*(not\b[\w\s]{0,25}?\b(stated|specified|mentioned|found|provided|given|available|"
                           r"applicable)|n/?a|none|unknown|tbd|nil)\b", re.I)
# Where each key fact of the snapshot is usually stated: lines to look at when the extraction did not find it
KEY_FACT_HINTS: Dict[str, "re.Pattern[str]"] = {
    "procuring_agency": re.compile(r"\b(procuring (agency|entity)|employer|purchaser|client)\b", re.I),
    "tender_no": re.compile(r"\b(tender|bid|rfp|ifb|reference|ref\.?)\s*(no|number|#)\b", re.I),
    "submission_method": re.compile(r"\b(e-?pads|e-?procurement|online|hard copy|sealed|single stage|two envelope)\b", re.I),
    "submission_deadline": re.compile(r"\b(deadline|last date|closing (date|time)|submi\w+ (date|time|before|by))\b", re.I),
    "bid_opening": re.compile(r"\b(bids?|tenders?|proposals?) (will|shall) be opened\b|\bopening (date|time)\b", re.I),
    "bid_security": re.compile(r"\bbid security\b|\bearnest money\b|\btender security\b|\bbid bond\b", re.I),
    "evaluation_method": re.compile(r"\b(evaluation (method|criteria|basis)|least cost|lowest evaluated|qcbs|quality and cost)\b", re.I),
    "passing_score": re.compile(r"\b(passing|qualifying) (score|marks)\b|\bminimum (score|marks)\b", re.I),
    "performance_guarantee": re.compile(r"\bperformance (security|guarantee|bond)\b", re.I),
    "clarification_deadline": re.compile(r"\b(clarification|quer(y|ies)|questions?)\b.{0,60}\b(deadline|last date|before|"
                                         r"latest by|no later than)\b", re.I),
    "bid_validity": re.compile(r"\bbid validity\b|\bvalid(ity)? (for|period of)\s+\d+\s*days\b|\bremain valid\b", re.I),
    "delivery_timeline": re.compile(r"\b(delivery|completion|implementation) (period|schedule|time(line)?)\b|\bwithin \d+\s*"
                                    r"(days|weeks|months) (of|from|after)\b", re.I),
    "warranty": re.compile(r"\bwarrant(y|ies)\b", re.I),
    "payment_terms": re.compile(r"\bpayment terms?\b|\badvance payment\b|\binclusive of (all )?(applicable )?taxes\b|"
                                r"\bcurrency of (the )?(bid|payment)\b", re.I),
    "site_visit": re.compile(r"\bsite (visit|survey|inspection)\b", re.I),
    "bidding_procedure": re.compile(r"\bsingle[\s-]stage\b|\btwo[\s-]stage\b|\b(one|two|single)[\s-]envelope\b", re.I),
    "bid_security_form": _SECURITY,
    "bid_security_in_favor_of": re.compile(rf"{_SECURITY.pattern}|{_IN_FAVOUR.pattern}", re.I),
    "bid_security_submission": _SECURITY,
    "pre_bid_meeting": _PRE_BID,
    "joint_venture": _JV,
}
_JV_YES = re.compile(r"\bmay (?:participate|bid|apply|submit)\b|\ballowed\b|\bpermitted\b|\beligible\b|\bcan (?:participate|bid)\b"
                     r"|\bindependently or as\b|\bacceptable\b", re.I)


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in _STOP}


def text_overlap(a: str, b: str) -> float:
    """Share of the shorter text's words found in the other (0..1)."""
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / min(len(wa), len(wb)) if wa and wb else 0.0


def dedupe_by_text(items: List[Any], text_of: Callable[[Any], str], *, min_share: float = 0.8,
                   keep: Optional[Callable[[Any, Any], Any]] = None) -> List[Any]:
    """One item per meaning: items whose texts share at least `min_share` of the shorter one's words are duplicates.
    `keep(kept, duplicate)` returns the item kept (default: the first seen), so it can merge the two."""
    out: List[Any] = []
    for item in items:
        text = text_of(item)
        twin = next((i for i, kept in enumerate(out) if text_overlap(text_of(kept), text) >= min_share), None)
        if twin is None:
            out.append(item)
        elif keep is not None:
            out[twin] = keep(out[twin], item)
    return out


def _clean_line(line: str) -> str:
    s = re.sub(r"<think>.*?</think>", "", line or "", flags=re.S)
    s = re.sub(r"^\s*(?:[-*+•◦▪·]|\d+[.)])\s+", "", s)  # list markers are layout, not RFP words
    return s.replace("**", "").strip().strip("|").strip()


def _rfp_file(ws_dir: Path) -> Optional[Path]:
    """The RFP text file of a bid: locked at Gate 1, or the reader's cache before that."""
    return next((p for p in (ws_dir / "artifacts" / "00_parsed_rfp.md", ws_dir / "evidence" / ".reader_cache" / "raw_parsed_rfp.md")
                 if p.is_file()), None)


def rfp_markdown(ws_dir: Path) -> str:
    """The RFP text of a bid: locked at Gate 1, or the reader's cache before that."""
    path = _rfp_file(ws_dir)
    return path.read_text(encoding="utf-8", errors="replace") if path else ""


# Built indexes per RFP file, reused while the file is unchanged (the qualification page reads them on every load).
_INDEX_CACHE: Dict[str, tuple] = {}
_INDEX_CACHE_MAX = 8


class Sources:
    def __init__(self, markdown: str) -> None:
        pages, _ = split_pages(markdown or "")
        self.pages = pages
        self.citations = Citations({"pages": pages})
        self.norm = [normalize(p["text"]) for p in pages]
        self.lines: List[tuple] = []  # (page index, clean line)
        for p_idx, page in enumerate(pages):
            for raw in page["text"].splitlines():
                line = _clean_line(raw)
                if len(line) >= 12 and not line.startswith("#") and not re.match(r"^\[?page \d+\]?$", line, re.I):
                    self.lines.append((p_idx, line))
        # words of each line and of each line + the next on its page, computed once (a passage's words are the
        # union of its lines' words, since lines are joined with a space)
        self.line_words = [_words(line) for _, line in self.lines]
        self.pair_words = [self.line_words[i] | self.line_words[i + 1]
                           if i + 1 < len(self.lines) and self.lines[i + 1][0] == p_idx else None
                           for i, (p_idx, _) in enumerate(self.lines)]

    @classmethod
    def for_workspace(cls, ws_dir: Path) -> Optional["Sources"]:
        """The index of a bid's RFP text, cached while the file is unchanged (same path, size and modified time)."""
        path = _rfp_file(ws_dir)
        if path is None:
            return None
        stat = path.stat()
        key, stamp = str(path.resolve()), (stat.st_mtime_ns, stat.st_size)
        cached = _INDEX_CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
        text = path.read_text(encoding="utf-8", errors="replace")
        built = cls(text) if text.strip() else None
        if len(_INDEX_CACHE) >= _INDEX_CACHE_MAX:
            _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
        _INDEX_CACHE[key] = (stamp, built)
        return built

    def _find(self, quote: str) -> Optional[int]:
        needle = normalize(quote)
        if len(needle) < 12:
            return None
        return next((i for i, page in enumerate(self.norm) if needle in page), None)

    def _closest(self, text: str, hint_pages: Optional[set] = None, min_share: float = 0.4) -> Optional[tuple]:
        """The RFP passage (one line, or a line and the next on the same page: requirements wrap) sharing most of the
        text's words: at least four, and `min_share` of them. Lines on the cited pages win ties."""
        wanted = _words(text)
        if len(wanted) < 4:
            return None
        best, hit = 0.0, None
        for i, (p_idx, line) in enumerate(self.lines):
            bonus = 0.05 if hint_pages and self.pages[p_idx]["label"] in hint_pages else 0
            for words, paired in ((self.line_words[i], False), (self.pair_words[i], True)):
                if words is None:
                    continue
                shared = len(wanted & words)
                score = shared / len(wanted) - (0.04 if paired else 0) + bonus  # prefer the shorter quote
                if shared >= 4 and score > best:
                    best, hit = score, (p_idx, f"{line} {self.lines[i + 1][1]}" if paired else line)
        return hit if hit and best >= min_share else None

    def _hint_pages(self, citation: str) -> set:
        nums = set(re.findall(r"(?:page|p\.)\s*(\d+)", citation or "", re.I))
        return {p["label"] for p in self.pages if re.search(r"p\.(\d+)$", p["label"]) and re.search(r"p\.(\d+)$", p["label"]).group(1) in nums}

    def source(self, quote: Optional[str], text: str, citation: str = "") -> Dict[str, Any]:
        """{quote, match: verified | closest | none, reference, page} for a requirement or clause."""
        hints = [c.strip() for c in re.split(r"[;\]\[]", citation or "") if c.strip()]
        quote = (quote or "").strip().strip('"“”')
        p_idx = self._find(quote) if quote else None
        if p_idx is not None:
            reference = self.citations.for_requirement({"quote": quote, "pages": [self.pages[p_idx]["label"]], "text": text})
            return {"quote": quote, "match": "verified", "reference": reference, "page": self.pages[p_idx]["label"]}
        pages = self._hint_pages(citation)
        hit = self._closest(quote or text, pages) or (self._closest(text, pages) if quote else None)
        if hit:
            p_idx, line = hit
            return {"quote": line, "match": "closest", "page": self.pages[p_idx]["label"],
                    "reference": self.citations.for_passage(self.pages[p_idx]["label"], line)}
        reference = self.citations.for_requirement({"pages": hints, "text": text}) if hints else ""
        return {"quote": None, "match": "none", "reference": reference or citation.strip("[] "), "page": None}

    def _lines_matching(self, pattern: "re.Pattern[str]", limit: int = 3) -> List[tuple]:
        return [(p, line) for p, line in self.lines if pattern.search(line)][:limit]

    def _fact(self, p_idx: int, value: str, quote: str) -> Dict[str, Any]:
        label = self.pages[p_idx]["label"]
        return {"value": value, "quote": quote, "match": "verified", "page": label,
                "reference": self.citations.for_passage(label, quote)}

    def _table_column(self, pattern: "re.Pattern[str]") -> Optional[tuple]:
        """(page index, value, row) from a table whose header has a column matching `pattern` (e.g. "Pre-Bid")."""
        for p_idx, page in enumerate(self.pages):
            rows = [r for r in page["text"].splitlines() if r.strip().startswith("|")]
            for i, row in enumerate(rows):
                cells = [c.strip() for c in row.strip().strip("|").split("|")]
                col = next((j for j, c in enumerate(cells) if pattern.search(c) and len(c) < 40), None)
                if col is None:
                    continue
                for data in rows[i + 1:i + 8]:  # header rows may continue ("Pre-Bid" / "Meeting"): the first dated value
                    values = [c.strip() for c in data.strip().strip("|").split("|")]
                    if col < len(values) and _WHEN.search(values[col]):
                        return p_idx, values[col], data.strip()
        return None

    def pre_bid_meeting(self) -> Optional[Dict[str, Any]]:
        when = _WHEN
        table = self._table_column(_PRE_BID)
        if table:
            return self._fact(table[0], table[1], table[2])
        hits = [(p, line) for p, line in self.lines if _PRE_BID.search(line)]
        dated = [h for h in hits if when.search(h[1])]
        if not dated:
            return None  # "pre-bid" only in passing (e.g. a clarification clause): no meeting is stated
        p_idx, line = dated[0]
        return self._fact(p_idx, line, line)

    def _near_security(self) -> List[tuple]:
        """Lines about bid security / earnest money, with the two lines after each (the form and payee often follow)."""
        out, seen = [], set()
        for i, (p_idx, line) in enumerate(self.lines):
            if _SECURITY.search(line):
                for j in range(i, min(i + 3, len(self.lines))):
                    if j not in seen and self.lines[j][0] == p_idx:
                        seen.add(j)
                        out.append(self.lines[j])
        return out

    def bid_security_form(self) -> Optional[Dict[str, Any]]:
        found: Dict[str, tuple] = {}
        for p_idx, line in self._near_security():
            for name, pattern in _INSTRUMENTS:
                if name not in found and pattern.search(line):
                    found[name] = (p_idx, line)
        if not found:
            return None
        p_idx, line = next(iter(found.values()))
        return self._fact(p_idx, ", ".join(found), line)

    def bid_security_in_favor_of(self) -> Optional[Dict[str, Any]]:
        for p_idx, line in self._near_security() + self.lines:
            m = _IN_FAVOUR.search(line)
            if m:
                payee = re.split(r"\s+(?:and|which|valid|for a period|amounting|equal to)\b", m.group(1).strip(" ,:"), maxsplit=1)[0]
                if len(payee) >= 3:
                    return self._fact(p_idx, payee.strip(" ,.;:"), line)
        return None

    def bid_security_submission(self) -> Optional[Dict[str, Any]]:
        """How the bid security is submitted: envelope, original / upload, validity, return or forfeiture (verbatim lines)."""
        rule = re.compile(r"\b(submit\w*|enclos\w*|attach\w*|envelope|original|upload\w*|scann\w*|valid\w*|return\w*|"
                          r"refund\w*|releas\w*|forfeit\w*|seal\w*)\b", re.I)
        picked: List[tuple] = []
        for p_idx, line in self._near_security():
            if rule.search(line) and (_SECURITY.search(line) or picked) and line not in [x[1] for x in picked]:
                picked.append((p_idx, line))
            if len(picked) == 3:
                break
        if not picked:
            return None
        return self._fact(picked[0][0], " ".join(x[1] for x in picked), picked[0][1])

    def joint_venture(self) -> Optional[Dict[str, Any]]:
        hits = self._lines_matching(_JV, 12)
        if not hits:
            return None
        for p_idx, line in hits:  # an explicit answer: "JV/Consortium or Association Allowed: No"
            m = re.search(r"(?:joint[\s-]?ventures?|\bjv\b|consorti\w+)[^.]{0,80}?\b(yes|no)\b", line, re.I)
            if m:
                return self._fact(p_idx, "Allowed" if m.group(1).lower() == "yes" else "Not allowed", line)
        refused = next((h for h in hits if _JV_NO.search(h[1]) and not re.search(r"\bblacklist|debar", h[1], re.I)), None)
        allowed = next((h for h in hits if _JV_YES.search(h[1]) and not re.search(r"\bblacklist|debar", h[1], re.I)), None)
        if refused and not allowed:
            return self._fact(refused[0], "Not allowed", refused[1])
        if allowed:
            return self._fact(allowed[0], "Allowed", allowed[1])
        return self._fact(hits[0][0], "Mentioned (see the quote)", hits[0][1])

    # ---------------------------------------------------------------- write-time checks of an extraction

    def key_facts(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        """Fills the snapshot facts code can read itself (pre-bid meeting, joint venture, bid security form, payee and
        submission) where the extraction left them empty or 'not stated', and adds code's date or figure to a stated
        value that has none (a venue without its date); returns each fact found with its source."""
        found: Dict[str, Any] = {}
        for key, finder in (("pre_bid_meeting", self.pre_bid_meeting), ("joint_venture", self.joint_venture),
                            ("bid_security_form", self.bid_security_form),
                            ("bid_security_in_favor_of", self.bid_security_in_favor_of),
                            ("bid_security_submission", self.bid_security_submission)):
            given = str(snapshot.get(key) or "").strip()
            hit = finder()
            if hit:
                found[key] = hit
                if not given or NOT_STATED_RE.match(given):
                    snapshot[key] = hit["value"]
                elif re.search(r"\d", hit["value"]) and not re.search(r"\d", given) and text_overlap(given, hit["value"]) < 0.6:
                    snapshot[key] = f"{hit['value']}; {given}"
            elif key not in snapshot:
                snapshot[key] = NOT_STATED
        return found

    def pages_text(self, citations: Iterable[str], max_chars: int = 16000) -> str:
        """The text of the pages these citations name ("[Page 12 / 3.1]"), each page once, in order, up to max_chars."""
        labels = set().union(*(self._hint_pages(c) for c in citations)) if citations else set()
        out: List[str] = []
        used = 0
        for page in self.pages:
            if page["label"] in labels:
                chunk = f"### [{page['label']}]\n{page['text']}"
                if used + len(chunk) > max_chars:
                    break
                out.append(chunk)
                used += len(chunk)
        return "\n\n".join(out)

    def fact_lines(self, key: str, limit: int = 6) -> List[Dict[str, str]]:
        """RFP lines where a key fact is usually stated (KEY_FACT_HINTS), for a targeted second look."""
        pattern = KEY_FACT_HINTS.get(key)
        return [{"page": self.pages[p]["label"], "text": line} for p, line in self._lines_matching(pattern, limit)] if pattern else []

    def uncovered_obligations(self, covered_texts: Iterable[str], limit: int = 60, *,
                              strong_only: bool = False) -> List[Dict[str, Any]]:
        """The completeness net: RFP lines with an obligation or eligibility word that no extracted item covers (no
        item shares at least half of the line's words). Strong ones (eligibility, mandatory, minimum, rejection) come
        first, in page order; `strong_only` keeps only those."""
        covered = [w for w in (_words(t) for t in covered_texts) if w]
        out: List[Dict[str, Any]] = []
        seen: set = set()
        for p_idx, line in self.lines:
            words = _words(line)
            key = frozenset(words)
            if len(words) < 5 or key in seen or not _OBLIGATION.search(line):
                continue
            seen.add(key)
            strong = bool(_STRONG_OBLIGATION.search(line))
            if (strong or not strong_only) and not any(len(words & c) >= 0.5 * len(words) for c in covered):
                out.append({"page": self.pages[p_idx]["label"], "text": line, "strong": strong})
        out.sort(key=lambda r: not r["strong"])
        return out[:limit]


GAP_KINDS = ("blocker", "action", "risk", "decision")


def gap_kind(gap: Dict[str, Any]) -> str:
    """The AI's kind when given; for older reports, read from the wording. Only an explicit blocker is a blocker."""
    kind = str(gap.get("kind") or "").strip().lower()
    if kind in GAP_KINDS:
        return kind
    blob = f"{gap.get('gap_title', '')} {gap.get('impact', '')} {gap.get('remediation_step', '')}".lower()
    title = str(gap.get("gap_title") or "").lower()
    if re.search(r"\b(undecided|decide|decision|strategy|choose|whether to)\b", title):
        return "decision"
    if re.search(r"\buncertain", blob):
        return "risk"
    if str(gap.get("severity") or "").upper() != "HIGH" and re.search(r"\b(may require|might|could|expir\w*|imminent|delay)\b", blob):
        return "risk"
    return "action"


_REPORT_CACHE: Dict[str, tuple] = {}


def enriched_report(report_path: Path, ws_dir: Path) -> Dict[str, Any]:
    """The stored qualification report with its sources (`enrich`), computed once per version of the report and of
    the RFP text: the page reads it on every load and while it polls. Each caller gets its own copy. Finding the
    sources is never fatal to showing the report."""
    rfp = _rfp_file(ws_dir)
    key, stamp = str(Path(report_path).resolve()), (file_stamp(report_path), file_stamp(rfp) if rfp else None)
    cached = _REPORT_CACHE.get(key)
    if cached is None or cached[0] != stamp:
        report = json.loads(Path(report_path).read_text(encoding="utf-8"))
        try:
            report = enrich(report, ws_dir)
        except Exception:  # noqa: BLE001 - the report is shown without sources
            pass
        if len(_REPORT_CACHE) >= _INDEX_CACHE_MAX:
            _REPORT_CACHE.pop(next(iter(_REPORT_CACHE)))
        cached = _REPORT_CACHE[key] = (stamp, report)
    return copy.deepcopy(cached[1])


def enrich(qualification: Dict[str, Any], ws_dir: Path) -> Dict[str, Any]:
    """Adds `source` to every requirement and clause, the code-read snapshot facts with their source, and a `kind`
    to every gap. The stored report is not changed. A quote the extraction marked `closest` stays marked for a check."""
    sources = Sources.for_workspace(ws_dir)
    facts = qualification.setdefault("key_facts_and_figures", {})
    for gap in facts.get("critical_gaps_and_remediation") or []:
        if isinstance(gap, dict):
            gap["kind"] = gap_kind(gap)
    if sources is None:
        return qualification
    items = [(r, str(r.get("requirement_text") or "")) for r in qualification.get("requirements") or [] if isinstance(r, dict)]
    items += [(c, f"{c.get('title', '')} {c.get('description', '')}") for c in facts.get("clauses") or [] if isinstance(c, dict)]
    for item, text in items:
        src = sources.source(item.get("rfp_quote"), text, str(item.get("rfp_citation") or ""))
        if item.get("quote_match") == "closest" and src["match"] == "verified":
            src["match"] = "closest"
        item["source"] = src
    facts["snapshot_sources"] = sources.key_facts(facts.setdefault("opportunity_snapshot", {}))
    return qualification
