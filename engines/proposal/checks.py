"""Step 5: checks (`proposal/checks.json`). Code decides; the AI is used only to find answering sentences in text a person
edited, and code verifies those sentences exist. Blocking issues stop Gate 3 and export unless overridden with a reason."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.proposal import diagrams, progress
from engines.proposal.citations import citation_problems, known_clause_numbers, requirement_citations
from engines.proposal.plan import AI_KINDS
from engines.proposal.retrieval import PROFILE, card_text
from engines.proposal.store import Ai, Store, config, normalize, now_iso, prompt
from engines.proposal.writer import refresh_code_sections

MONEY = re.compile(r"(?i)(?:\b(?:PKR|Rs\.?|USD|US\$|AUD|EUR|GBP)\s?|[$€£]\s?)\d[\d,]*(?:\.\d+)?(?:\s?(?:million|billion|mn|bn|m|k)\b)?"
                   r"|\b\d[\d,]*(?:\.\d+)?\s?(?:PKR|rupees|dollars)\b")
NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w])")
INPUT_NEEDED = re.compile(r"\[INPUT NEEDED:?([^\]]*)\]", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def _digits(text: str) -> str:
    return re.sub(r"[^\d.]", "", text).strip(".")


def _sentence_in(sentence: str, markdown_norm: str) -> bool:
    needle = normalize(sentence)
    return len(needle) >= 8 and needle in markdown_norm


def recheck_coverage(section: Dict[str, Any], reqs: List[Dict[str, Any]], ai: Ai) -> List[Dict[str, Any]]:
    """After a person edits a section: which assigned requirements the new text answers (sentences verified)."""
    if not reqs or not section.get("markdown", "").strip():
        return []
    result = ai.json("check", prompt("coverage"), "## Section\n" + section["markdown"] + "\n\n## Requirements\n"
                     + json.dumps([{"id": r["id"], "text": r["text"]} for r in reqs], ensure_ascii=False))
    text_norm = normalize(section["markdown"])
    valid = {r["id"] for r in reqs}
    return [a for a in result.get("answered") or [] if isinstance(a, dict) and a.get("id") in valid
            and _sentence_in(str(a.get("sentence") or ""), text_norm)]


def run_checks(workspace: Path, knowledge, ai: Optional[Ai] = None, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = cfg or config()
    store = Store(workspace)
    progress.step(workspace, "check", 0, 1)
    plan = store.need("plan.json", "Checks")
    package = store.need("rfp_package.json", "Checks")
    inputs = store.read("bid_inputs.json") or {}
    refresh_code_sections(workspace)
    severity = cfg["checks"]["severity"]
    reqs = {r["id"]: r for r in package["requirements"] if not r.get("not_applicable")}
    rfp_text = "\n".join(p["text"] for p in package["pages"])
    rfp_norm = normalize(rfp_text)
    inputs_text = json.dumps(inputs, ensure_ascii=False)
    brief_text = json.dumps(plan["brief"], ensure_ascii=False)
    company_norm = normalize("\n".join(card_text(knowledge, c["id"]) or "" for c in knowledge.cards(PROFILE))) if knowledge else ""
    cert_patterns = [re.compile(p, re.I) for p in cfg["checks"]["certification_patterns"]]
    claim_patterns = [re.compile(r"^\W*" + p, re.I) for p in cfg["checks"].get("claim_patterns") or []]
    all_cites = requirement_citations(package)
    clause_numbers = known_clause_numbers(package, all_cites)
    cites_text = "\n".join(all_cites.values()) + "\n" + "\n".join(p["label"] for p in package["pages"])
    issues: List[Dict[str, Any]] = []

    def issue(rule: str, message: str, section_id: Optional[str] = None, requirement_id: Optional[str] = None,
              level: Optional[str] = None) -> None:
        issues.append({"id": f"C{len(issues) + 1:03d}", "rule": rule, "severity": level or severity.get(rule, "warning"),
                       "message": message, "section_id": section_id, "requirement_id": requirement_id})

    covered: set = set()
    planned = {s["id"]: s for s in plan["sections"]}
    all_sections = list(store.sections(plan))
    if ai is not None:
        to_recheck = [
            sec for sec in all_sections
            if sec.get("kind") == "written"
            and sec.get("edited")
            and sec.get("coverage_hash") != _hash(sec.get("markdown") or "")
        ]
        if to_recheck:
            def _recheck_one(sec: Dict[str, Any]) -> tuple[Dict[str, Any], List[Dict[str, Any]]]:
                ps = planned.get(sec["id"], {})
                ans = recheck_coverage(sec, [reqs[r] for r in ps.get("requirement_ids", []) if r in reqs], ai)
                return sec, ans

            rechecked = ai.map(_recheck_one, to_recheck) if len(to_recheck) > 1 else [_recheck_one(to_recheck[0])]
            for sec, ans in rechecked:
                sec["requirements_answered"] = ans
                sec["coverage_hash"] = _hash(sec.get("markdown") or "")
                store.write(f"sections/{sec['id']}.json", sec)  # metadata only: no new version, so open editors stay valid

    for section in all_sections:
        sid, markdown = section["id"], section.get("markdown") or ""
        text_norm = normalize(markdown)
        for match in INPUT_NEEDED.finditer(markdown):
            issue("input_needed", f"Unresolved input: {match.group(1).strip() or 'value needed'}", sid)
        if section.get("kind") == "diagrams":
            _diagram_issues(section, issue, cert_patterns, company_norm, inputs_text + rfp_text)
        if section.get("kind") != "written":
            continue
        planned_section = planned.get(sid, {})
        if section.get("state") == "stale":
            issue("stale", "The brief changed after this section was written: regenerate or review it.", sid, level="warning")

        covered |= {a["id"] for a in section.get("requirements_answered") or []
                    if _sentence_in(str(a.get("sentence") or ""), text_norm)}

        sources = [inputs_text, brief_text, rfp_text, cites_text]
        for claim in section.get("claims") or []:
            for card_id in claim.get("cards") or []:
                text = card_text(knowledge, card_id)
                if text is None:
                    issue("unknown_card", f"Cites '{card_id}', which is not in the company's external knowledge: "
                                          f"\"{str(claim.get('sentence'))[:120]}\"", sid)
                else:
                    sources.append(text)
        sources += [card_text(knowledge, e["id"]) or "" for e in section.get("evidence") or []]
        source_digits = {_digits(n) for n in NUMBER.findall("\n".join(sources))}

        for pattern in cert_patterns:
            for mention in {m.group(0).strip() for m in pattern.finditer(markdown)}:
                if normalize(mention) in company_norm:
                    continue
                if normalize(mention) in rfp_norm:
                    issue("unheld_certification", f"'{mention}' is asked for by the RFP but the company knowledge holds no record "
                                                  "of it: do not claim it unless the bid team confirms.", sid, level="warning")
                else:
                    issue("unheld_certification", f"Mentions '{mention}', which the company knowledge does not hold.", sid)
        # only cited sentences count: "recommended" text is future tense, so a stated fact there is still uncited
        backed = [b for b in (normalize(str(c.get("sentence") or "")) for c in section.get("claims") or [] if c.get("cards")) if b]
        for sentence in SENTENCE.split(markdown):
            sentence = sentence.strip().lstrip("#>*-• ").strip()
            if any(p.match(sentence) for p in claim_patterns):
                norm = normalize(sentence)
                if not any(b in norm or norm in b for b in backed):
                    issue("uncited_claim", f"States a company fact without cited evidence: \"{sentence[:160]}\"", sid)
        for amount in {m.group(0).strip() for m in MONEY.finditer(markdown)}:
            if _digits(amount) and _digits(amount) not in {_digits(n) for n in NUMBER.findall(inputs_text + rfp_text)}:
                issue("price_in_text", f"Money amount '{amount}' in written text is not from the bid inputs or the RFP.", sid)
        plain = MONEY.sub("", markdown)
        for pattern in cert_patterns:  # "ISO 27001" is checked above as a certification, not as a number
            plain = pattern.sub("", plain)
        unsupported = sorted({n for n in NUMBER.findall(plain) if len(_digits(n)) >= 2
                              and _digits(n) not in source_digits})
        if unsupported:
            issue("unsupported_number", "Numbers not found in the company evidence, brief, inputs or RFP: "
                  + ", ".join(unsupported[:12]), sid)
        problems = citation_problems(markdown, clause_numbers)
        if problems["empty"]:
            issue("empty_citation", "An RFP reference is empty (" + ", ".join(problems["empty"][:5]) + "): cite the clause, "
                  "heading and page, or write \"Our proposal\".", sid)
        if problems["unknown"]:
            issue("unknown_citation", "Cites clause(s) that are not in the RFP: " + ", ".join(problems["unknown"][:8]), sid)
        if problems["internal"]:
            issue("internal_source", "Names internal working material as a source (" + ", ".join(problems["internal"][:5])
                  + "): cite the RFP, or write \"Our proposal\".", sid)
        for phrase in cfg["checks"]["banned_phrases"]:
            if phrase.lower() in markdown.lower():
                issue("banned_phrase", f"Avoid '{phrase}'.", sid)
        limit = planned_section.get("word_limit")
        if limit and len(markdown.split()) > int(limit):
            issue("word_limit", f"{len(markdown.split())} words; the limit is {limit}.", sid)
        if section.get("recommended"):
            issue("recommended_text", f"{len(section['recommended'])} sentence(s) are recommended text without company "
                                      "evidence: review before submission.", sid)

    for sid, planned_section in planned.items():
        if planned_section["kind"] in AI_KINDS and not store.section(sid):
            issue("not_written", f"Section '{planned_section['title']}' has not been written yet.", sid, level="blocking")
        for rid in planned_section.get("requirement_ids") or []:
            req = reqs.get(rid)
            if req and req["priority"] != "desirable" and rid not in covered and store.section(sid):
                issue("uncovered_mandatory", f"{rid} is not answered: {req['text'][:160]}", sid, rid)

    counts = {level: sum(1 for i in issues if i["severity"] == level) for level in ("blocking", "warning", "info")}
    mandatory = [r for r in reqs.values() if r["priority"] != "desirable" and any(r["id"] in s.get("requirement_ids", [])
                                                                                  for s in plan["sections"])]
    result = {"checked_at": now_iso(), "counts": counts, "issues": issues,
              "coverage": {"mandatory_assigned": len(mandatory), "covered": sum(1 for r in mandatory if r["id"] in covered)}}
    store.write("checks.json", result)
    store.write_artifact("04_checks.md", render_checks(result, planned))
    return result


def _diagram_issues(section: Dict[str, Any], issue, cert_patterns: List[re.Pattern], company_norm: str, money_sources: str) -> None:
    """The Solution Diagrams section: diagrams that failed or are not drawn yet, and their labels' prices and certifications."""
    sid = section["id"]
    for failed in section.get("diagram_errors") or []:
        issue("diagram_failed", f"'{failed['title']}' could not be written ({failed['error']}): rewrite this section.", sid)
    for d in section.get("diagrams") or []:
        if d.get("render_error"):
            issue("diagram_failed", f"Figure {d['figure']} '{d['title']}' does not draw ({d['render_error'][:120]}): rewrite "
                                    "this section.", sid)
    pending = [d for d in diagrams.unrendered(section) if not d.get("render_error")]
    if pending:
        issue("diagram_not_rendered", "Open this section in the app to draw " + ", ".join(f"Figure {d['figure']}" for d in pending)
              + " before export; until then the Word file shows a placeholder.", sid)
    labels = "\n".join(diagrams.mermaid_labels(d.get("mermaid") or "") for d in section.get("diagrams") or [])
    for pattern in cert_patterns:
        for mention in {m.group(0).strip() for m in pattern.finditer(labels)}:
            if normalize(mention) not in company_norm:
                issue("unheld_certification", f"A diagram mentions '{mention}', which the company knowledge does not hold.", sid)
    money_digits = {_digits(n) for n in NUMBER.findall(money_sources)}
    for amount in {m.group(0).strip() for m in MONEY.finditer(labels)}:
        if _digits(amount) and _digits(amount) not in money_digits:
            issue("price_in_text", f"Money amount '{amount}' in a diagram is not from the bid inputs or the RFP.", sid)
    if section.get("diagrams"):
        issue("diagram_review", f"{len(section['diagrams'])} proposed diagram(s): the technical team should review them before "
                                "submission (download the .mmd source to edit in any Mermaid viewer).", sid)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def render_checks(result: Dict[str, Any], planned: Dict[str, Any]) -> str:
    c, cov = result["counts"], result["coverage"]
    lines = ["# Proposal Checks", "", f"{c['blocking']} blocking · {c['warning']} warnings · {c['info']} info · "
             f"mandatory requirements answered: {cov['covered']}/{cov['mandatory_assigned']}", ""]
    for level in ("blocking", "warning", "info"):
        found = [i for i in result["issues"] if i["severity"] == level]
        if found:
            lines.append(f"## {level.title()}")
            lines += [f"- [{planned.get(i['section_id'], {}).get('title', i['section_id'] or 'proposal')}] {i['message']}"
                      for i in found]
            lines.append("")
    return "\n".join(lines) + "\n"
