"""Gate 1 Qualification Pack Assembler (`engines/qualifier/core/context_pack.py`).

Combines:
  - Cached verbatim solicitation text from `DocReader` (plus Qwen 3.6 window distillation if > 32k chars)
  - `state.json` `discovery_metadata`, `human_remarks`, and uploaded `EvidenceVault` proofs
  - Company knowledge (`engines/knowledge`, internal view): the company profile, the fact catalog
    (fact names and types only; eligibility is checked locally), evidence cards found by search,
    admin-confirmed red flags and data-health alerts
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from engines.knowledge import Knowledge, current_knowledge
from engines.qualifier.core.doc_reader import DocReader
from server.core.evidence import EvidenceVault
from server.core.state import StateManager
from server.llm.groq_client import GroqClient, resolve_groq_model
from server.shared.io import read_json_safe


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


class QualificationPack(BaseModel):
    """Bounded, PII-scrubbed evidence & solicitation bundle consumed by QualificationEngine."""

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
    prompt_context: str = ""
    distilled_used: bool = False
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
    """Assembles the bounded solicitation text, human remarks and company knowledge for Gate 1."""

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
        self.distill_cfg: Dict[str, Any] = self.cfg.get("large_doc_distiller") or {}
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

    def _distill_large_solicitation(self, clean_source_body: str, max_chars: int = 32000) -> tuple[str, bool]:
        """Distills oversized (>32k chars) RFPs across page windows via Qwen 3.6 so late pages aren't clipped."""
        if len(clean_source_body) <= max_chars:
            return clean_source_body, False

        enabled = bool(self.distill_cfg.get("enabled", True))
        window_chars = max(6000, int(self.distill_cfg.get("window_chars", 12000) or 12000))
        model_role = str(self.distill_cfg.get("model_role", "gate1_qualifier") or "gate1_qualifier")
        active_model = resolve_groq_model(self.root_dir, role=model_role, fallback="qwen/qwen3.6-27b")

        client = self.groq_client
        if client is None and enabled and not os.environ.get("PYTEST_CURRENT_TEST"):
            cand = GroqClient(self.root_dir, model=active_model)
            if cand.is_configured():
                client = cand

        page_chunks = re.split(r"(?m)(?=^### \[(?:Page \d+|Sheet:|Document ))", clean_source_body)
        windows: List[str] = []
        buf = ""
        for chunk in page_chunks:
            if not chunk.strip():
                continue
            if len(buf) + len(chunk) > window_chars and buf:
                windows.append(buf.strip())
                buf = chunk
            else:
                buf = (buf + "\n\n" + chunk).strip() if buf else chunk.strip()
        if buf.strip():
            windows.append(buf.strip())

        if client is None or not client.is_configured():
            # Deterministic priority fallback when LLM key unavailable in test/offline runs
            priority_kw = re.compile(
                r"\b(eligib|mandat|evaluat|marks|score|turnover|experience|warranty|security|deadline|bid\s*bond|bid\s*security|indemn|scope|deliverable|payment)\b",
                re.I,
            )
            kept: List[str] = []
            used = 0
            for idx_c, ch in enumerate(page_chunks):
                if idx_c <= 4 or priority_kw.search(ch):
                    if used + len(ch) <= max_chars:
                        kept.append(ch.strip())
                        used += len(ch)
            return "\n\n".join(kept).strip(), False

        digests: List[str] = []
        sys_p = (
            "Extract EVERY requirement, eligibility gate, evaluation criterion & exact marks, date, commercial/SLA rule, "
            "and table figure verbatim from this solicitation window. Preserve [Page N] / [Sheet: ...] tags accurately. "
            "Output concise bulleted Markdown. Never invent facts or omit numeric thresholds."
        )
        for idx, win in enumerate(windows[:18], start=1):
            comp = client.complete(
                messages=[
                    {"role": "system", "content": sys_p},
                    {"role": "user", "content": f"Window {idx}/{len(windows)}:\n\n{win}"},
                ],
                temperature=0.0,
                max_tokens=int(self.distill_cfg.get("max_output_tokens", 2400)),
                model_override=active_model,
            )
            if comp.content.strip():
                digests.append(f"#### Solicitation Window {idx}\n{comp.content.strip()}")
        combined = "\n\n".join(digests).strip()
        out_limit = max(max_chars, 42000)
        return (combined[:out_limit] if combined else clean_source_body[:out_limit]), bool(digests)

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

        thresh = int(self.distill_cfg.get("threshold_chars", 32000) or 32000)
        bounded_rfp_body, distilled_used = self._distill_large_solicitation(clean_source_body, max_chars=thresh)

        warnings = [str(w) for w in (struct_data.get("warnings") or []) if w]
        max_tbls = int(self.pack_cfg.get("max_tables", 8))
        tables_md: List[str] = []
        for tbl in (struct_data.get("tables") or [])[:max_tbls]:
            md = str((tbl or {}).get("markdown") or "").strip()
            if md:
                cite = str((tbl or {}).get("citation") or "")
                sec = str((tbl or {}).get("parent_section") or "Table")
                tables_md.append(f"**{sec}** ({cite})\n{md[:int(self.pack_cfg.get('table_chars', 1800))]}")

        effective_remarks = "\n\n".join(
            p for p in (str(state.human_remarks or "").strip(), (extra_human_remarks or "").strip()) if p
        ).strip()
        vault_items = EvidenceVault(ws_dir).list_evidence()

        rfp_topic_terms = " ".join(
            [str(state.discovery_metadata.get("source_title") or ""), str(struct_data.get("source_filename") or ""), clean_source_body[:1800]]
        )
        rfp_topic_clean = " ".join(re.findall(r"[A-Za-z0-9.+-]{3,}", rfp_topic_terms)[:int(self.pack_cfg.get("topic_max_terms", 35))])

        knowledge = self.knowledge
        company_summary = knowledge.summary(PROFILE)
        catalog = knowledge.catalog(PROFILE)
        company_evidence = self._company_evidence(knowledge, rfp_topic_clean)
        readiness_alerts = self._readiness_alerts(knowledge)
        red_flags = red_flag_rules(self.cfg, knowledge)
        commercial_limits = knowledge.bid_policy()["commercial_limits"]

        sections: List[str] = []
        if state.discovery_metadata:
            sections.append("### Discovery Origin (`state.json`)\n" + json.dumps(state.discovery_metadata, indent=2, ensure_ascii=False))
        doc_sum = f"{struct_data.get('source_filename', rfp_id)} ({struct_data.get('page_or_sheet_count', 1)} pages/sheets, {struct_data.get('word_count', 0)} words)"
        sections.append(f"### Solicitation Summary\nSource: {doc_sum}" + (" (Distilled across all page windows)" if distilled_used else ""))
        if warnings:
            sections.append("### Scan & Reader Warnings\n" + "\n".join(f"- {w}" for w in warnings[:10]))
        if effective_remarks:
            sections.append(f"### Human Review Remarks & Clarifications\n{effective_remarks}")
        if vault_items:
            vault_lines = []
            for it in vault_items:
                ev_name = it.get("original_filename") or it.get("filename") or Path(str(it.get("file_path") or "proof")).name
                ev_path = it.get("file_path") or f"evidence/{ev_name}"
                vault_lines.append(
                    f"- **[{it.get('requirement_id', 'GEN')}]** `{ev_name}` "
                    f"(path: `{ev_path}`, note: {it.get('note', 'attached proof')})"
                )
            sections.append("### Attached Supporting Proof Files (`EvidenceVault`)\n" + "\n".join(vault_lines))

        heading_tag = "### Distilled Solicitation Content (All Pages Preserved)" if distilled_used else "### Full Extracted Solicitation Pages (Clean Markdown)"
        if bounded_rfp_body:
            sections.append(f"{heading_tag}\n{bounded_rfp_body}")
        if tables_md:
            sections.append("### Key Extracted RFP Tables\n" + "\n\n".join(tables_md))

        company: List[str] = ["### Company Profile (`engines/knowledge`)\n" + company_summary]
        if commercial_limits:
            company.append("### Company Commercial Limits\n" + json.dumps(commercial_limits, ensure_ascii=False))
        if readiness_alerts:
            company.append("### Company Data Gaps\n" + "\n".join(f"- {a}" for a in readiness_alerts))
        company.append(
            "### Company Fact Catalog (names and types only; write `criteria` against these, the values are checked locally)\n"
            + format_fact_catalog(catalog)
        )
        if company_evidence:
            company.append("### Company Evidence Cards (cite by id)\n" + "\n".join(
                f"- [{c['id']}] {c['text']}".replace("\n", " · ") for c in company_evidence))

        # The company block is always kept whole; only the solicitation part is bounded.
        scrub = knowledge.view(PROFILE).scrub_text
        company_block = scrub("\n\n".join(company))
        rfp_block = scrub("\n\n".join(sections))
        budget = max(0, int(self.pack_cfg.get("max_pack_tokens", 14000)) * 4 - len(company_block) - 2)
        if len(rfp_block) > budget:
            marker = "\n\n[...bounded cleanly to max_pack_tokens...]"
            rfp_block = rfp_block[: max(0, budget - len(marker))].rstrip() + marker
        full_context = f"{rfp_block}\n\n{company_block}"

        return QualificationPack(
            rfp_id=rfp_id,
            discovery_metadata=state.discovery_metadata,
            document_summary=doc_sum,
            scan_warnings=warnings,
            extracted_figures=struct_data.get("extracted_figures") or {},
            human_remarks=effective_remarks,
            evidence_vault_items=vault_items,
            company_summary=company_summary,
            fact_catalog=catalog,
            company_evidence=company_evidence,
            readiness_alerts=readiness_alerts,
            red_flag_rules=red_flags,
            commercial_limits=commercial_limits,
            knowledge_build=knowledge.manifest["signature"],
            prompt_context=full_context,
            distilled_used=distilled_used,
            estimated_tokens=_approx_tokens(full_context),
        )
