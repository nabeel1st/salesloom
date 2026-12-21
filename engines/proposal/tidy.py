"""One clean-up pass for every written section, run when a section is written and again when it is exported (so text a
person edited, and older drafts, follow the same rules). Code, not the AI, guarantees:

1. Tables are well formed: every row starts and ends with "|", no blank lines inside a table, a separator row under the
   header, and every row has the header's number of cells (the AI sometimes drops the closing "|", which broke tables).
2. Citation columns are consistent: a column headed "§", "Reference", "Clause", "Source" ... is renamed "RFP reference"
   and every empty, invented ("§1"), internal ("Brief") or dash cell is filled with the exact RFP citation of the
   row's requirement, or "Our proposal" when the RFP sets no such requirement. A column that is "Our proposal" on
   every row is removed: it cites nothing.
3. Internal requirement ids (REQ-D04) never reach the client: a column of ids becomes (or merges into) the "RFP reference"
   column, and an id in the text becomes the RFP's own reference: "the RFP requirement (§2.4.1 Minimum Performance
   Benchmarks, p.9)". Made-up citations ("§Technical Requirement – …, p.-") are replaced or removed.
4. Placeholders whose value is known are filled: [Project Name], [Client], [Company Name].
Remaining [Bracketed] placeholders are highlighted in the Word file (export.py) so the bid team cannot miss them."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from engines.proposal.citations import (INTERNAL_SOURCES, Citations, is_broken_cite, known_clause_numbers,
                                        requirement_citations, requirement_ids_to_references)

ROW_ID = re.compile(r"\b((?:REQ-[A-Z]?|RQ-)\d+)\b")
ONLY_IDS = re.compile(r"^\s*(?:(?:REQ-[A-Z]?|RQ-)\d+)(?:\s*[,;/&]\s*(?:(?:REQ-[A-Z]?|RQ-)\d+))*\s*$")
SEPARATOR = re.compile(r"^:?-{2,}:?$")
REFERENCE_HEADERS = {"§", "ref.", "reference", "references", "rfp reference", "rfp ref", "rfp ref.", "rfp clause", "clause",
                     "clause / ref", "rfp section", "rfp §", "§ ref", "source", "rfp source", "citation", "rfp citation",
                     "basis", "rfp basis"}
REQUIREMENT_HEADERS = ("requirement", "obligation", "criterion", "criteria", "parameter", "dimension", "aspect", "metric",
                       "item", "area", "baseline area", "control", "term", "deliverable", "question")
PROPOSAL_HEADERS = ("commitment", "our ", "proposed", "position", "response")  # our side of the row, never the query
EMPTY_CELLS = {"", "—", "–", "-", "--", "n/a", "na", "none", "tbd", "nil", "not applicable", "§", "§ —", "§ -", "§ –",
               "§—", "§-", "§ n/a"}
NOT_IN_RFP = re.compile(r"not (?:specified|stated|set|defined|mentioned|given)(?: in (?:the )?rfp)?|our proposal|proposed by us",
                        re.I)
PLACEHOLDER_KEYS = {
    "project": ("project name", "project", "project title", "rfp title", "rfp name", "tender title", "tender name"),
    "client": ("client", "client name", "procuring agency", "purchaser", "employer", "customer"),
    "company": ("company", "company name", "bidder", "bidder name", "our company", "vendor name", "firm name"),
}


def company_name(knowledge, fallback: str = "") -> str:
    """The bidder's name from the company knowledge card "company:company" ("Company: APP IN SNAP ...")."""
    card = knowledge.card("company:company", "external") if knowledge is not None else None
    if card and ":" in card.get("title", ""):
        return card["title"].split(":", 1)[1].strip()
    return fallback


class Tidy:
    def __init__(self, package: Dict[str, Any], plan: Optional[Dict[str, Any]] = None, company: str = "") -> None:
        self.citations = Citations(package)
        self.cites = requirement_citations(package)
        self.known = known_clause_numbers(package, self.cites)
        self._req_words = {r["id"]: _words(r.get("text") or "") for r in package.get("requirements") or []
                           if not r.get("not_applicable")}
        self._proposal_cols: set = set()
        tender = package.get("tender") or {}
        brief = (plan or {}).get("brief") or {}
        values = {"project": str(brief.get("project_name") or tender.get("title") or ""),
                  "client": str(brief.get("client") or tender.get("client") or ""), "company": company}
        self.placeholders = {key: values[group] for group, keys in PLACEHOLDER_KEYS.items() for key in keys
                             if values[group]}

    # ---------------------------------------------------------------- public

    def section(self, markdown: str) -> str:
        text = (markdown or "").replace("\u2011", "-").replace("\u2010", "-")
        text = self._tables(text)
        text = requirement_ids_to_references(text, self.cites)
        return self._placeholders(text)

    # ---------------------------------------------------------------- tables

    def _tables(self, markdown: str) -> str:
        lines = markdown.splitlines()
        out: List[str] = []
        i = 0
        while i < len(lines):
            if not _is_row(lines[i]):
                out.append(lines[i])
                i += 1
                continue
            block: List[str] = []
            width = len(_cells(lines[i]))
            while i < len(lines):
                if _is_row(lines[i]):
                    block.append(lines[i])
                    i += 1
                    continue
                nxt = i
                while nxt < len(lines) and not lines[nxt].strip():
                    nxt += 1
                starts_new_table = nxt + 1 < len(lines) and _is_row(lines[nxt + 1]) and _is_separator(_cells(lines[nxt + 1]))
                if (nxt > i and nxt < len(lines) and _is_row(lines[nxt]) and len(_cells(lines[nxt])) == width
                        and not starts_new_table):
                    i = nxt  # blank lines inside one table (the AI spaced its rows): skip them
                    continue
                break
            out += self._table(block)
        return "\n".join(out)

    def _table(self, block: List[str]) -> List[str]:
        rows = [_cells(line) for line in block]
        header = rows[0]
        body = [r for r in rows[1:] if any(c.strip() for c in r) and not _is_separator(r)]
        width = len(header)
        fixed = []
        for row in body:
            if len(row) > width:  # extra cells: the AI split a cell on "|"; keep the text in the last column
                row = row[:width - 1] + [" / ".join(c for c in row[width - 1:] if c)]
            fixed.append(row + [""] * (width - len(row)))
        header, fixed = self._id_columns(header, fixed)
        header, fixed = self._references(header, fixed)
        width = len(header)
        return ["| " + " | ".join(header) + " |", "|" + "---|" * width] + ["| " + " | ".join(r) + " |" for r in fixed]

    def _id_columns(self, header: List[str], rows: List[List[str]]):
        """A column holding only requirement ids ("Ref", "Req. ID") is internal: when the table has a reference column
        the ids are kept long enough to fill it, then the column goes; otherwise it becomes the "RFP reference" column."""
        id_cols = [j for j in range(len(header))
                   if any(r[j].strip() for r in rows) and all(not r[j].strip() or ONLY_IDS.match(r[j]) for r in rows)]
        if not id_cols:
            return header, rows
        names = [h.strip().strip("*").strip().lower() for h in header]
        has_ref = any(h in REFERENCE_HEADERS for j, h in enumerate(names) if j not in id_cols)
        if not has_ref:
            keep = id_cols[0]
            for row in rows:
                ids = [i for i in dict.fromkeys(ROW_ID.findall(row[keep])) if self.cites.get(i)]
                row[keep] = "; ".join(dict.fromkeys(self.cites[i] for i in ids)) or ""
            header = ["RFP reference" if j == keep else h for j, h in enumerate(header)]
            id_cols = id_cols[1:]
        else:  # move the ids into the reference cells that need them, before the id column goes
            ref_cols = [j for j, h in enumerate(names) if h in REFERENCE_HEADERS and j not in id_cols]
            for row in rows:
                ids = [i for j in id_cols for i in ROW_ID.findall(row[j]) if self.cites.get(i)]
                for j in ref_cols:
                    if ids and self._needs_reference(row[j]):
                        row[j] = "; ".join(dict.fromkeys(self.cites[i] for i in ids))
        drop = set(id_cols)
        return ([h for j, h in enumerate(header) if j not in drop],
                [[c for j, c in enumerate(r) if j not in drop] for r in rows])

    def _references(self, header: List[str], rows: List[List[str]]):
        names = [h.strip().strip("*").strip().lower() for h in header]
        ref_cols = [j for j, h in enumerate(names) if h in REFERENCE_HEADERS]
        if not ref_cols:
            return header, rows
        req_cols = [j for j, h in enumerate(names) if j not in ref_cols and any(k in h for k in REQUIREMENT_HEADERS)
                    and not any(k in h for k in PROPOSAL_HEADERS)]
        if not req_cols:
            req_cols = [j for j in range(len(header)) if j not in ref_cols][:1]
        self._proposal_cols = {j for j, h in enumerate(names) if any(k in h for k in PROPOSAL_HEADERS)}
        header = ["RFP reference" if j in ref_cols else h for j, h in enumerate(header)]
        for row in rows:
            for j in ref_cols:
                if self._needs_reference(row[j]):
                    row[j] = self._reference_for(row, req_cols, ref_cols)
        # a reference column that says "Our proposal" on every row cites nothing: the whole table is our own offer
        empty = {j for j in ref_cols if rows and all(r[j].strip().strip("*").strip().lower() in ("our proposal", "") for r in rows)}
        if empty and len(header) - len(empty) >= 2:
            header = [h for j, h in enumerate(header) if j not in empty]
            rows = [[c for j, c in enumerate(r) if j not in empty] for r in rows]
        return header, rows

    def _needs_reference(self, cell: str) -> bool:
        value = cell.strip().strip("*").strip()
        low = value.lower()
        if low in EMPTY_CELLS or all(p.strip() in INTERNAL_SOURCES for p in low.split("/") if p.strip()):
            return True
        if ONLY_IDS.match(value) or ROW_ID.search(value) or is_broken_cite(value):
            return True  # internal ids, or a citation the AI made up ("Technical Requirement – …, p.-")
        numbers = re.findall(r"§\s*(\d+(?:\.\d+)*)", value)
        if value.startswith("§") and (not numbers or any(n not in self.known for n in numbers)):
            return True  # "§1" or a clause that is not in this RFP
        return False

    def _reference_for(self, row: List[str], req_cols: List[int], ref_cols: List[int]) -> str:
        text = " ".join(row)  # ids anywhere in the row, the reference cell itself included ("REQ-D02 (made up)")
        ids = [i for i in dict.fromkeys(ROW_ID.findall(text)) if self.cites.get(i)]
        if ids:
            return "; ".join(dict.fromkeys(self.cites[i] for i in ids))
        requirement = " ".join(row[j] for j in req_cols)
        if NOT_IN_RFP.search(requirement):
            return "Our proposal"
        wider = " ".join(c for j, c in enumerate(row) if j not in ref_cols and j not in self._proposal_cols)
        for query in dict.fromkeys([requirement, wider]):
            found = self._matching_requirement(query) or self.citations.best_match(query)
            if found:
                return found
        return "Our proposal"

    def _matching_requirement(self, text: str) -> Optional[str]:
        """The citation of the extracted requirement the row is about (most shared words, at least two and most of
        the row's own words)."""
        wanted = _words(text)
        if len(wanted) < 2:
            return None
        best, cite = 0, None
        for rid, words in self._req_words.items():
            score = len(wanted & words)
            if score > best:
                best, cite = score, self.cites.get(rid)
        return cite if best >= max(2, -(-len(wanted) * 4 // 10)) else None

    # ---------------------------------------------------------------- placeholders

    def _placeholders(self, markdown: str) -> str:
        def fill(match: "re.Match[str]") -> str:
            return self.placeholders.get(match.group(1).strip().lower(), match.group(0))
        text = re.sub(r"\[([^\[\]\n]{2,40})\](?!\()", fill, markdown)
        for value in set(self.placeholders.values()):  # "[Project Name] (AJ&K ONE)" filled -> "AJ&K ONE (AJ&K ONE)"
            text = re.sub(re.escape(value) + r"\s*\(\s*" + re.escape(value) + r"\s*\)", value.replace("\\", r"\\"), text)
        return text


_STOP = {"with", "from", "that", "this", "shall", "must", "will", "should", "have", "been", "their", "which", "where",
         "within", "into", "such", "each", "other", "than", "also", "provide", "required", "requirement", "support",
         "bidder", "vendor", "full", "all"}


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 3 and w not in _STOP}


def _is_row(line: str) -> bool:
    s = line.strip()
    return s.startswith("|") and s.count("|") >= 2


def _is_separator(row: List[str]) -> bool:
    cells = [c.replace(" ", "") for c in row if c.strip()]
    return bool(cells) and all(SEPARATOR.match(c) for c in cells)


def _cells(line: str) -> List[str]:
    s = line.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") else s
    return [c.strip() for c in s.split("|")]
