"""Exact RFP sources for the Gate 1 page: what each requirement and clause says word for word, and where.

Code, never the AI, decides what the page shows as a quote:
- a quote the AI copied is shown only when it is found in the RFP text ("verified");
- otherwise the RFP line that best matches the requirement is shown ("closest match"), or nothing;
- the reference (clause, heading, page) is resolved by `engines.proposal.citations`, as in the proposals.

Also reads two facts straight from the RFP text when the report lacks them: the pre-bid meeting and whether a joint
venture / consortium may bid. And labels each Gate 1 gap with its kind (blocker, action, risk, decision)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.proposal.citations import Citations
from engines.proposal.package import split_pages
from engines.proposal.store import normalize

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
_JV_YES = re.compile(r"\bmay (?:participate|bid|apply|submit)\b|\ballowed\b|\bpermitted\b|\beligible\b|\bcan (?:participate|bid)\b"
                     r"|\bindependently or as\b|\bacceptable\b", re.I)


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in _STOP}


def _clean_line(line: str) -> str:
    s = re.sub(r"<think>.*?</think>", "", line or "", flags=re.S)
    s = re.sub(r"^\s*(?:[-*+•◦▪·]|\d+[.)])\s+", "", s)  # list markers are layout, not RFP words
    return s.replace("**", "").strip().strip("|").strip()


def rfp_markdown(ws_dir: Path) -> str:
    """The RFP text of a bid: locked at Gate 1, or the reader's cache before that."""
    for path in (ws_dir / "artifacts" / "00_parsed_rfp.md", ws_dir / "evidence" / ".reader_cache" / "raw_parsed_rfp.md"):
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")
    return ""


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

    @classmethod
    def for_workspace(cls, ws_dir: Path) -> Optional["Sources"]:
        text = rfp_markdown(ws_dir)
        return cls(text) if text.strip() else None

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
            candidates = [line]
            if i + 1 < len(self.lines) and self.lines[i + 1][0] == p_idx:
                candidates.append(f"{line} {self.lines[i + 1][1]}")
            for passage in candidates:
                shared = len(wanted & _words(passage))
                score = shared / len(wanted) - (0.04 if passage is not line else 0)  # prefer the shorter quote
                score += 0.05 if hint_pages and self.pages[p_idx]["label"] in hint_pages else 0
                if shared >= 4 and score > best:
                    best, hit = score, (p_idx, passage)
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


def enrich(qualification: Dict[str, Any], ws_dir: Path) -> Dict[str, Any]:
    """Adds `source` to every requirement and clause, pre-bid / joint-venture facts with their source, and a `kind`
    to every gap. The stored report is not changed."""
    sources = Sources.for_workspace(ws_dir)
    facts = qualification.setdefault("key_facts_and_figures", {})
    for gap in facts.get("critical_gaps_and_remediation") or []:
        if isinstance(gap, dict):
            gap["kind"] = gap_kind(gap)
    if sources is None:
        return qualification
    for req in qualification.get("requirements") or []:
        if isinstance(req, dict):
            req["source"] = sources.source(req.get("rfp_quote"), str(req.get("requirement_text") or ""), str(req.get("rfp_citation") or ""))
    for clause in facts.get("clauses") or []:
        if isinstance(clause, dict):
            clause["source"] = sources.source(clause.get("rfp_quote"), f"{clause.get('title', '')} {clause.get('description', '')}",
                                              str(clause.get("rfp_citation") or ""))
    snap = facts.setdefault("opportunity_snapshot", {})
    found: Dict[str, Any] = {}
    for key, finder in (("pre_bid_meeting", sources.pre_bid_meeting), ("joint_venture", sources.joint_venture),
                        ("bid_security_form", sources.bid_security_form),
                        ("bid_security_in_favor_of", sources.bid_security_in_favor_of),
                        ("bid_security_submission", sources.bid_security_submission)):
        given = str(snap.get(key) or "").strip()
        hit = finder()
        if hit:
            found[key] = hit
            if not given or re.match(r"^not (stated|specified|mentioned)", given, re.I):
                snap[key] = hit["value"]
        elif key not in snap:
            snap[key] = "Not stated in the tender documents"
    facts["snapshot_sources"] = found
    return qualification
