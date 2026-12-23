"""Gate 1 Qualification Pack Assembler (`engines/qualifier/core/context_pack.py`).

Combines, PII-scrubbed:
  - the whole solicitation text read by `DocReader`, split into page windows for extraction (nothing is cut or
    summarised: every page is read by the extraction calls)
  - the bid context: `state.json` `discovery_metadata`, `human_remarks`, reader warnings and uploaded `EvidenceVault` proofs
  - company knowledge (`engines/knowledge`, internal view): the company profile, the fact catalog (fact names and types
    only; eligibility is checked locally), evidence cards found by search, admin-confirmed red flags, data-health alerts
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from engines.knowledge import Knowledge, current_knowledge
from engines.qualifier.core.doc_reader import DocReader
from server.core.evidence import EvidenceVault
from server.core.state import StateManager
from server.llm.groq_client import GroqClient
from server.shared.io import read_json_safe

_PAGE_SPLIT = re.compile(r"(?m)(?=^### \[(?:Page \d+|Sheet:)|^## \[Document \d+)")


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def rfp_windows(markdown: str, max_chars: int, overlap_chars: int = 0) -> List[str]:
    """The solicitation in windows of whole pages, in page order. A page longer than a window is split at line breaks,
    each piece keeping its page header. Each window names the document it is in, and from the second window on starts
    with the end of the previous one (`overlap_chars`, marked as context) so text running across a break is seen whole."""
    max_chars = max(2000, int(max_chars))
    pieces: List[str] = []
    for chunk in _PAGE_SPLIT.split(markdown or ""):
        chunk = chunk.strip()
        if not chunk:
            continue
        header, _, body = chunk.partition("\n")
        if len(chunk) <= max_chars or chunk.startswith("## [Document"):
            pieces.append(chunk)
            continue
        part = header
        for line in body.splitlines():
            if len(part) + len(line) + 1 > max_chars and part != header:
                pieces.append(part)
                part = f"{header} (continued)"
            part += "\n" + line
        pieces.append(part)

    windows: List[str] = []
    current, document = "", ""
    for piece in pieces:
        if piece.startswith("## [Document"):
            document = piece.splitlines()[0]
        if current and len(current) + len(piece) + 2 > max_chars:
            windows.append(current)
            tail = current[-overlap_chars:].split("\n", 1)[-1] if overlap_chars > 0 else ""
            current = "\n\n".join(p for p in (
                document if document and not piece.startswith("## [Document") else "",
                f"[End of the previous window, for context only]\n{tail}" if tail else "") if p)
        current = f"{current}\n\n{piece}".strip()
    if current:
        windows.append(current)
    return windows


class QualificationPack(BaseModel):
    """PII-scrubbed solicitation, bid context and company knowledge consumed by QualificationEngine."""

    rfp_id: str
    discovery_metadata: Dict[str, Any] = Field(default_factory=dict)
    document_summary: str = ""
    scan_warnings: List[str] = Field(default_factory=list)
    extracted_figures: Dict[str, Any] = Field(default_factory=dict)
    human_remarks: str = ""
    evidence_vault_items: List[Dict[str, Any]] = Field(default_factory=list)
    company_summary: str = ""
    fact_catalog: List[Dict[str, Any]] = Field(default_factory=list)
    company_evidence: List[Dict[str, Any]] = Field(default_factory=list)
    readiness_alerts: List[str] = Field(default_factory=list)
    red_flag_rules: List[Dict[str, Any]] = Field(default_factory=list)
    commercial_limits: Optional[Dict[str, Any]] = None
    knowledge_build: str = ""
    rfp_text: str = ""            # every page, as read
    windows: List[str] = Field(default_factory=list)  # rfp_text in extraction windows
    bid_context: str = ""         # discovery origin, reader warnings, human remarks, uploaded proofs
    company_block: str = ""       # the company side of every prompt (see company_context)
    estimated_tokens: int = 0


PROFILE = "internal"  # Gate 1 is an internal decision; the external view is for proposals


def format_fact_catalog(catalog: List[Dict[str, Any]]) -> str:
    """The fact catalog as the LLM sees it: names, types and units, never values; count facts also list
    the allowed values of their `where` filters."""
    lines = []
    for f in catalog:
        line = f"- {f['fact']} ({f['type']}{', ' + f['unit'] if f.get('unit') else ''}; {f['instances']} recorded)"
        if f.get("where_values"):
            line += "; where values: " + "; ".join(f"{k} in [{', '.join(map(str, v))}]" for k, v in f["where_values"].items())
            line += "; capability_ids are the <id> of the capability:<id> facts"
        lines.append(line)
    return "\n".join(lines)


def red_flag_rules(cfg: Dict[str, Any], knowledge: Knowledge) -> List[Dict[str, Any]]:
    """Manual rules from settings plus admin-confirmed company red flags (never auto-derived)."""
    manual = cfg.get("red_flag_rules") or {}
    rules = [r for r in (manual.get("rules") or []) if isinstance(r, dict) and r.get("patterns")] if manual.get("enabled", True) else []
    return rules + [{"label": r["statement"], "patterns": r["patterns"], "severity": r["severity"].upper()}
                    for r in knowledge.bid_policy()["red_flags"]]


class QualificationPackAssembler:
    """Assembles the solicitation, the bid context and company knowledge for Gate 1."""

    def __init__(
        self,
        root_dir: Path | str,
        *,
        knowledge: Optional[Knowledge] = None,
        groq_client: Optional[GroqClient] = None,
    ) -> None:
        from engines.qualifier.core.validator import load_qualifier_settings

        self.root_dir = Path(root_dir).resolve()
        self.cfg: Dict[str, Any] = load_qualifier_settings(self.root_dir)
        self.pack_cfg: Dict[str, Any] = self.cfg.get("context_pack") or {}
        self.extract_cfg: Dict[str, Any] = self.cfg.get("extraction") or {}
        self._knowledge = knowledge
        self.groq_client = groq_client

    @property
    def knowledge(self) -> Knowledge:
        return self._knowledge or current_knowledge()

    def _company_evidence(self, knowledge: Knowledge, topic: str) -> List[Dict[str, Any]]:
        """Evidence cards for the RFP's topic (similarity questions: comparable projects, capabilities)."""
        top_k = int(self.pack_cfg.get("top_k_per_query", 5))
        found: Dict[str, Dict[str, Any]] = {}
        for template in (self.pack_cfg.get("search_queries") or {}).values():
            for hit in knowledge.search(str(template).format(topic=topic), PROFILE, top_k=top_k)["results"]:
                found.setdefault(hit["id"], {"id": hit["id"], "title": hit["title"], "text": hit["text"][:int(self.pack_cfg.get("evidence_card_chars", 420))],
                                             "evidence_ids": hit.get("evidence_ids") or []})
        return list(found.values())

    def _readiness_alerts(self, knowledge: Knowledge) -> List[str]:
        view = knowledge.view(PROFILE)
        severities = set(self.pack_cfg.get("data_alert_severities") or ["critical", "warning"])
        return [f"[DATA {i['severity'].upper()}] {view.scrub_text(i['message'])} ({i['pointer']})"
                for i in knowledge.health.get("issues") or [] if i["severity"] in severities][:int(self.pack_cfg.get("max_data_alerts", 16))]

    def company_context(self, *topic_texts: str) -> Dict[str, Any]:
        """The company side of every qualification prompt (full and preliminary verdicts alike): profile, commercial
        limits, data gaps, the fact catalog and the evidence cards matching the RFP's topic. `block` is the scrubbed
        prompt text; the other keys are the same data for the report."""
        knowledge = self.knowledge
        topic = " ".join(re.findall(r"[A-Za-z0-9.+-]{3,}", " ".join(topic_texts))[:int(self.pack_cfg.get("topic_max_terms", 35))])
        ctx: Dict[str, Any] = {
            "summary": knowledge.summary(PROFILE),
            "catalog": knowledge.catalog(PROFILE),
            "evidence": self._company_evidence(knowledge, topic),
            "alerts": self._readiness_alerts(knowledge),
            "limits": knowledge.bid_policy()["commercial_limits"],
        }
        parts: List[str] = ["### Company Profile (`engines/knowledge`)\n" + ctx["summary"]]
        if ctx["limits"]:
            parts.append("### Company Commercial Limits\n" + json.dumps(ctx["limits"], ensure_ascii=False))
        if ctx["alerts"]:
            parts.append("### Company Data Gaps\n" + "\n".join(f"- {a}" for a in ctx["alerts"]))
        parts.append("### Company Fact Catalog (names and types only; write `criteria` against these, the values are "
                     "checked locally)\n" + format_fact_catalog(ctx["catalog"]))
        if ctx["evidence"]:
            parts.append("### Company Evidence Cards (cite by id)\n" + "\n".join(
                f"- [{c['id']}] {c['text']}".replace("\n", " · ") for c in ctx["evidence"]))
        ctx["block"] = knowledge.view(PROFILE).scrub_text("\n\n".join(parts))
        return ctx

    def assemble(self, rfp_id: str, *, extra_human_remarks: str = "") -> QualificationPack:
        ws_dir = (self.root_dir / "workspaces" / rfp_id).resolve()
        state = StateManager(ws_dir).load()

        md_path = DocReader.resolve_cached_markdown_path(ws_dir)
        struct_path = DocReader.resolve_cached_structure_path(ws_dir)
        struct_data = (read_json_safe(struct_path, default={}) or {}) if struct_path else {}
        if not isinstance(struct_data, dict):
            struct_data = {}

        if md_path is None or not md_path.is_file():
            # Self-heal: read input files cleanly into cache if missing
            in_dir = ws_dir / "input"
            in_files = sorted(p for p in in_dir.iterdir() if p.is_file()) if in_dir.is_dir() else []
            if in_files:
                DocReader(self.root_dir, groq_client=self.groq_client).read_to_workspace_cache(
                    in_files, workspace_dir=ws_dir, rfp_id=rfp_id
                )
                md_path = DocReader.resolve_cached_markdown_path(ws_dir)
                struct_path = DocReader.resolve_cached_structure_path(ws_dir)
                struct_data = (read_json_safe(struct_path, default={}) or {}) if struct_path else {}

        raw_rfp = md_path.read_text(encoding="utf-8", errors="replace") if (md_path and md_path.is_file()) else ""
        marker_idx = raw_rfp.find("# Source Document:")
        clean_source_body = (raw_rfp[marker_idx:] if marker_idx >= 0 else raw_rfp).strip()
        warnings = [str(w) for w in (struct_data.get("warnings") or []) if w]
        effective_remarks = "\n\n".join(
            p for p in (str(state.human_remarks or "").strip(), (extra_human_remarks or "").strip()) if p
        ).strip()
        vault_items = EvidenceVault(ws_dir).list_evidence()

        knowledge = self.knowledge
        scrub = knowledge.view(PROFILE).scrub_text
        company_ctx = self.company_context(
            str(state.discovery_metadata.get("source_title") or ""), str(struct_data.get("source_filename") or ""),
            clean_source_body[:1800])

        doc_sum = f"{struct_data.get('source_filename', rfp_id)} ({struct_data.get('page_or_sheet_count', 1)} pages/sheets, {struct_data.get('word_count', 0)} words)"
        sections: List[str] = [f"### Solicitation\nSource: {doc_sum}"]
        if state.discovery_metadata:
            sections.append("### Discovery Origin (`state.json`)\n" + json.dumps(state.discovery_metadata, indent=2, ensure_ascii=False))
        if warnings:
            sections.append("### Scan & Reader Warnings\n" + "\n".join(f"- {w}" for w in warnings[:10]))
        if effective_remarks:
            sections.append(f"### Human Review Remarks & Clarifications\n{effective_remarks}")
        if vault_items:
            vault_lines = []
            for it in vault_items:
                ev_name = it.get("original_filename") or it.get("filename") or Path(str(it.get("file_path") or "proof")).name
                vault_lines.append(f"- **[{it.get('requirement_id', 'GEN')}]** `{ev_name}` (cite as `evidence/{ev_name}`, "
                                   f"note: {it.get('note', 'attached proof')})")
            sections.append("### Attached Supporting Proof Files (`EvidenceVault`)\n" + "\n".join(vault_lines))

        rfp_text = scrub(clean_source_body)
        bid_context = scrub("\n\n".join(sections))
        windows = rfp_windows(rfp_text, int(self.extract_cfg.get("window_tokens", 6000)) * 4,
                              int(self.extract_cfg.get("window_overlap_chars", 800)))
        return QualificationPack(
            rfp_id=rfp_id,
            discovery_metadata=state.discovery_metadata,
            document_summary=doc_sum,
            scan_warnings=warnings,
            extracted_figures=struct_data.get("extracted_figures") or {},
            human_remarks=effective_remarks,
            evidence_vault_items=vault_items,
            company_summary=company_ctx["summary"],
            fact_catalog=company_ctx["catalog"],
            company_evidence=company_ctx["evidence"],
            readiness_alerts=company_ctx["alerts"],
            red_flag_rules=red_flag_rules(self.cfg, knowledge),
            commercial_limits=company_ctx["limits"],
            knowledge_build=knowledge.manifest["signature"],
            rfp_text=rfp_text,
            windows=windows,
            bid_context=bid_context,
            company_block=company_ctx["block"],
            estimated_tokens=_approx_tokens(rfp_text) + _approx_tokens(bid_context) + _approx_tokens(company_ctx["block"]),
        )
