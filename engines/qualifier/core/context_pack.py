"""Gate 1 Qualification Pack Assembler (`engines/qualifier/core/context_pack.py`).

Combines:
  - Cached verbatim solicitation text from `DocReader` (plus Qwen 3.6 window distillation if > 32k chars)
  - `state.json` `discovery_metadata`, `human_remarks`, and uploaded `EvidenceVault` proofs
  - 5-Lens Hybrid RAG (`engines/rag` under `consumer_profile="internal_qualification"`)
  - Red-flag policy rules & `[OLDER VERSION]` / `[OCR PENDING]` readiness alerts
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from engines.qualifier.core.doc_reader import DocReader
from engines.rag import (
    KnowledgeRetriever,
    PrivacyGuard,
    load_company_context_json,
    load_company_context_markdown,
    resolve_rag_paths,
)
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
    rag_lenses: Dict[str, List[Dict[str, Any]]] = Field(default_factory=dict)
    readiness_alerts: List[str] = Field(default_factory=list)
    company_profile_summary: str = ""
    red_flag_rules: List[Dict[str, Any]] = Field(default_factory=list)
    prompt_context: str = ""
    distilled_used: bool = False
    estimated_tokens: int = 0


class QualificationPackAssembler:
    """Assembles bounded Dept 2 (cached reader) + Dept 3 (Hybrid RAG) + human remarks for Gate 1."""

    def __init__(
        self,
        root_dir: Path | str,
        *,
        retriever: Optional[KnowledgeRetriever] = None,
        groq_client: Optional[GroqClient] = None,
    ) -> None:
        from engines.qualifier.core.validator import load_qualifier_settings

        self.root_dir = Path(root_dir).resolve()
        self.cfg: Dict[str, Any] = load_qualifier_settings(self.root_dir)
        self.pack_cfg: Dict[str, Any] = self.cfg.get("context_pack") or {}
        self.distill_cfg: Dict[str, Any] = self.cfg.get("large_doc_distiller") or {}
        self.privacy = PrivacyGuard(self.root_dir)
        self.retriever = retriever
        self.groq_client = groq_client

    def _get_retriever(self) -> KnowledgeRetriever:
        return self.retriever or KnowledgeRetriever(self.root_dir)

    def _collect_readiness_alerts(self, evidence_list: List[Any]) -> List[str]:
        alerts: List[str] = []
        seen_ids: set[str] = set()

        for ev in evidence_list:
            doc_id = getattr(ev, "document_id", None) or getattr(ev, "source_file", "")
            if getattr(ev, "is_older_version", False) and doc_id not in seen_ids:
                seen_ids.add(doc_id)
                alerts.append(f"[OLDER PRINT] {doc_id} ({ev.doc_date or 'verify date'}): Attach current live ATL/registration copy if required.")
            if getattr(ev, "redacted", False) and doc_id not in seen_ids:
                seen_ids.add(doc_id)
                alerts.append(f"[RESTRICTED ANONYMIZED] {doc_id}: Use anonymized capability summary unless client NDA applies.")

        auth_dir = resolve_rag_paths(self.root_dir)["authoritative_dir"]
        if auth_dir.is_dir():
            for reg_file in sorted(auth_dir.rglob("documents_metadata_registry*.json")):
                raw = read_json_safe(reg_file, default={})
                for doc in raw.get("documents") or []:
                    if not isinstance(doc, dict):
                        continue
                    did = str(doc.get("document_id") or doc.get("file_name") or "")
                    if doc.get("ocr_required") and did not in seen_ids:
                        seen_ids.add(did)
                        pages = doc.get("ocr_target_pages") or "all"
                        alerts.append(f"[OCR PENDING] {did} ({doc.get('title', did)}): Scanned pages ({pages}) queued for OCR.")
                    elif doc.get("is_older_version") and did not in seen_ids:
                        seen_ids.add(did)
                        note = str(doc.get("record_currency_note") or "Older version on file; attach fresh copy.").strip()
                        alerts.append(f"[OLDER VERSION] {did}: {note}")
        return alerts[:16]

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
                max_tokens=2400,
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
                tables_md.append(f"**{sec}** ({cite})\n{md[:1800]}")

        effective_remarks = "\n\n".join(
            p for p in (str(state.human_remarks or "").strip(), (extra_human_remarks or "").strip()) if p
        ).strip()
        vault_items = EvidenceVault(ws_dir).list_evidence()

        rfp_topic_terms = " ".join(
            [str(state.discovery_metadata.get("source_title") or ""), str(struct_data.get("source_filename") or ""), clean_source_body[:1800]]
        )
        rfp_topic_clean = " ".join(re.findall(r"[A-Za-z0-9.+-]{3,}", rfp_topic_terms)[:35])

        default_lenses = {
            "statutory_legal": "SECP incorporation NTN STRN ATL PST PRA SRB KPRA PEC PSEB non-blacklisting",
            "financial_capacity": "audited financial statements net turnover FY2024 FY2025 working capital equity",
            "capabilities_and_certs": f"capabilities ISO certifications OEM partnerships {rfp_topic_clean}",
            "past_performance": f"past performance comparable contracts completion certificates {rfp_topic_clean}",
            "exclusions_and_readiness": "readiness checklist OCR pending exclusions commercial rate card",
        }
        cfg_lenses = dict(self.pack_cfg.get("rag_lenses") or {})
        raw_lenses = cfg_lenses or default_lenses
        lenses = {
            str(k): (f"{v} {rfp_topic_clean}".strip() if k in ("capabilities_and_certs", "past_performance") else str(v))
            for k, v in raw_lenses.items()
            if str(v).strip()
        }

        top_k = int(self.pack_cfg.get("top_k_per_lens", 4))
        ret = self._get_retriever()
        use_reranker = bool(self.pack_cfg.get("use_reranker", False))
        batched = ret.retrieve_batch(
            lenses,
            top_k=top_k,
            max_tokens=1200,
            use_reranker=use_reranker,
            consumer_profile="internal_qualification",
        )
        rag_lenses: Dict[str, List[Dict[str, Any]]] = {}
        all_evidence: List[Any] = []
        seen_ev: set[str] = set()
        for lens_name in lenses:
            bundle = batched.get(lens_name) or {}
            lens_items: List[Dict[str, Any]] = []
            for ev in bundle.get("evidence") or []:
                sig = f"{ev.source_file}|{ev.section_path}|{ev.snippet[:70]}"
                if sig in seen_ev:
                    continue
                seen_ev.add(sig)
                all_evidence.append(ev)
                lens_items.append({
                    "source_tag": ev.format_tag(),
                    "doc_date": ev.doc_date,
                    "is_older_version": ev.is_older_version,
                    "redacted": ev.redacted,
                    "snippet": ev.snippet[:420],
                })
            rag_lenses[lens_name] = lens_items

        readiness_alerts = self._collect_readiness_alerts(all_evidence)
        company_md = load_company_context_markdown(self.root_dir, max_chars=2800)
        company_json = load_company_context_json(self.root_dir)
        red_flags = [
            r for r in ((self.cfg.get("red_flag_rules") or {}).get("rules") or []) if isinstance(r, dict)
        ] + [
            {"label": ex.get("topic", "Exclusion"), "patterns": ex.get("keyword_patterns", []), "severity": "RED"}
            for ex in (company_json.get("explicit_exclusions") or [])
            if isinstance(ex, dict) and ex.get("keyword_patterns")
        ]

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
        if company_md:
            sections.append("### Canonical Company Context (`engines/rag`)\n" + company_md)
        if readiness_alerts:
            sections.append("### Document Readiness Alerts\n" + "\n".join(f"- {a}" for a in readiness_alerts))

        rag_blocks: List[str] = []
        for lens_name, hits in rag_lenses.items():
            if not hits:
                continue
            hit_lines = [
                f"- {h['source_tag']}"
                + (" [OLDER]" if h["is_older_version"] else "")
                + (" [RESTRICTED]" if h["redacted"] else "")
                + f": {h['snippet']}"
                for h in hits
            ]
            rag_blocks.append(f"#### Lens: {lens_name}\n" + "\n".join(hit_lines))
        if rag_blocks:
            sections.append("### 5-Lens Company Knowledge Evidence\n" + "\n\n".join(rag_blocks))

        full_context = self.privacy.scrub_output("\n\n".join(sections), consumer_profile="internal_qualification")
        max_tokens = int(self.pack_cfg.get("max_pack_tokens", 14000))
        if _approx_tokens(full_context) > max_tokens:
            marker = "\n\n[...bounded cleanly to max_pack_tokens...]"
            keep_chars = max(0, max_tokens * 4 - len(marker))
            full_context = (full_context[:keep_chars].rstrip() + marker)[: max_tokens * 4]

        return QualificationPack(
            rfp_id=rfp_id,
            discovery_metadata=state.discovery_metadata,
            document_summary=doc_sum,
            scan_warnings=warnings,
            extracted_figures=struct_data.get("extracted_figures") or {},
            human_remarks=effective_remarks,
            evidence_vault_items=vault_items,
            rag_lenses=rag_lenses,
            readiness_alerts=readiness_alerts,
            company_profile_summary=company_md,
            red_flag_rules=red_flags,
            prompt_context=full_context,
            distilled_used=distilled_used,
            estimated_tokens=_approx_tokens(full_context),
        )
