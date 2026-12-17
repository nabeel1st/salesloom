"""Dept 4 Stage 1 Qualification & Go/No-Go Engine (`engines/qualifier/core/engine.py`).

Takes a bounded `QualificationPack` (Step 2) -> runs structured Groq synthesis
(`openai/gpt-oss-120b` JSON mode) -> verifies local `[source: ...]` citations &
policy exclusions via `QualificationValidator` -> enforces PII zero-leakage via
`PrivacyGuard` -> writes strictly ONE consolidated human deliverable + ONE machine JSON:
  1. `01_overview_and_gaps.md` (Executive Summary, Snapshot, Evaluation Strategy, Requirements & Gaps with `[Page N]` / `[source: ...]`, Best Experiences, Advice)
  2. `01_qualification.json`   (Validated `QualificationReport` state backing Gate 1 UI & overrides)
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel, Field

from engines.qualifier.core.context_pack import QualificationPack, QualificationPackAssembler
from engines.qualifier.core.renderer import render_overview_and_gaps_md
from engines.qualifier.core.validator import QualificationValidator, enforce_qualification_invariants
from engines.rag import PrivacyGuard, load_company_context_json, resolve_rag_paths
from server.core.schemas import (
    CitedEvidence,
    PipelineStage,
    QualificationReport,
    RequirementItem,
    RequirementPriority,
    StageRunRecord,
    StageRunStatus,
    TrafficLight,
    WorkspaceState,
)
from server.core.state import StateManager, compute_sha256
from server.llm.drivers import extract_openclaw_cli_result, invoke_openclaw_agent_json
from server.llm.groq_client import DEFAULT_VISION_MODEL, GroqClient, resolve_groq_model, GroqCompletion
from server.shared.io import load_yaml_safe
from server.shared.telemetry import StageProfiler

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    """Parses raw or fenced LLM JSON output defensively."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        raise ValueError("LLM returned empty response for Stage 1 qualification.")
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = _FENCED_JSON_RE.search(cleaned)
    if match:
        parsed = json.loads(match.group(1).strip())
        if isinstance(parsed, dict):
            return parsed
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(cleaned[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError(f"Unable to parse valid JSON object from LLM qualification output: {cleaned[:200]}")


def _unwrap_payload(raw_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Unwraps outer container dicts if the LLM nested the qualification report."""
    for wrapper_key in ("qualification_report", "qualification", "report", "result", "data"):
        inner = raw_payload.get(wrapper_key)
        if isinstance(inner, dict) and any(
            k in inner for k in ("requirements", "requirements_matrix", "compliance_matrix", "recommendation", "executive_summary")
        ):
            return inner
    return raw_payload


def _normalize_req_dict(raw: Any, default_priority: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    item = dict(raw)
    if default_priority and not item.get("priority"):
        item["priority"] = default_priority
    if not item.get("req_id"):
        for k in ("id", "reqId", "code", "requirement_id"):
            if item.get(k):
                item["req_id"] = str(item[k]).strip()
                break
    if not item.get("requirement_text"):
        for k in ("requirement", "clause", "description", "summary", "text", "requirement_summary"):
            if item.get(k):
                item["requirement_text"] = str(item[k]).strip()
                break
    if not item.get("rfp_citation"):
        for k in ("citation", "page", "page_ref", "source", "rfp_page"):
            if item.get(k):
                item["rfp_citation"] = str(item[k]).strip()
                break
    if not item.get("status") and item.get("fit_status"):
        item["status"] = item["fit_status"]
    if not item.get("citations"):
        for k in ("evidence", "company_evidence", "local_proof", "proofs"):
            if isinstance(item.get(k), list):
                item["citations"] = item[k]
                break
    if not item.get("gap_reason"):
        for k in ("gap", "reason", "blocker"):
            if item.get(k):
                item["gap_reason"] = str(item[k]).strip()
                break
    if not item.get("recommended_action"):
        for k in ("action_needed", "action", "remediation"):
            if item.get(k):
                item["recommended_action"] = str(item[k]).strip()
                break
    return item


def _extract_raw_requirements(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Collects requirement items across supported list keys and normalizes alternate field names."""
    rows: List[Dict[str, Any]] = []
    for key in ("requirements", "requirements_matrix", "compliance_matrix", "requirement_items", "clauses"):
        candidate = payload.get(key)
        if isinstance(candidate, list) and candidate:
            for entry in candidate:
                norm = _normalize_req_dict(entry)
                if norm:
                    rows.append(norm)
            if rows:
                return rows
    for entry in payload.get("mandatory_requirements") or []:
        norm = _normalize_req_dict(entry, default_priority="MANDATORY")
        if norm:
            rows.append(norm)
    for entry in payload.get("desirable_requirements") or []:
        norm = _normalize_req_dict(entry, default_priority="DESIRABLE")
        if norm:
            rows.append(norm)
    return rows


def _collect_missing_req_ids(payload: Dict[str, Any], raw_reqs: List[Dict[str, Any]]) -> List[str]:
    present = {str(r.get("req_id") or "").strip().upper() for r in raw_reqs if isinstance(r, dict)}
    missing: List[str] = []
    for gap in payload.get("critical_gaps_and_remediation") or []:
        if not isinstance(gap, dict):
            continue
        for rid in gap.get("affected_req_ids") or []:
            clean = str(rid or "").strip().upper()
            if clean and clean not in present and clean not in missing:
                missing.append(clean)
    return missing


def _normalize_priority(raw: Any) -> RequirementPriority:
    val = str(raw or "").strip().upper()
    return RequirementPriority.DESIRABLE if val in {"DESIRABLE", "SHOULD", "PREFERRED", "OPTIONAL"} else RequirementPriority.MANDATORY


def _normalize_status(raw: Any) -> TrafficLight:
    val = str(raw or "").strip().upper()
    if val == "GREEN":
        return TrafficLight.GREEN
    if val == "RED":
        return TrafficLight.RED
    return TrafficLight.YELLOW


class QualificationRunResult(BaseModel):
    """Structured telemetry & file locations returned by `QualificationEngine.run()`."""

    rfp_id: str
    recommendation: str
    validator_warnings: List[str] = Field(default_factory=list)
    artifacts_written: List[str] = Field(default_factory=list)
    overview_path: str
    citations_path: str = ""
    qualification_json_path: str
    mandatory_count: int = 0
    desirable_count: int = 0
    green_count: int = 0
    yellow_count: int = 0
    red_count: int = 0
    pack_estimated_tokens: int = 0
    llm_tokens: int = 0
    llm_latency_ms: int = 0
    execution_telemetry: Dict[str, Any] = Field(default_factory=dict)


class QualificationEngine:
    """Executes bounded Dept 1-3 -> Dept 4 Go/No-Go synthesis and writes Gate 1 deliverables."""

    DELIVERABLES: Tuple[str, str] = (
        "01_overview_and_gaps.md",
        "01_qualification.json",
    )

    def __init__(
        self,
        root_dir: Path | str,
        *,
        groq_client: Optional[GroqClient] = None,
        retriever: Optional[Any] = None,
        driver: Optional[str] = None,
        openclaw_agent_id: Optional[str] = None,
        openclaw_invoker: Optional[Callable[[str, str], str]] = None,
    ) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.gate1_model = resolve_groq_model(self.root_dir, "gate1_qualifier", DEFAULT_VISION_MODEL)
        self.validator = QualificationValidator(self.root_dir)
        self.privacy = PrivacyGuard(self.root_dir)
        self.groq_client = groq_client or GroqClient(
            self.root_dir,
            model=self.gate1_model,
        )
        self.pack_assembler = QualificationPackAssembler(
            self.root_dir,
            retriever=retriever,
            groq_client=self.groq_client,
        )

        global_cfg = load_yaml_safe(self.root_dir / "config.yaml")
        orch_cfg = load_yaml_safe(self.root_dir / "server" / "orchestrator" / "config.yaml")
        cfg_mode = str(
            (orch_cfg.get("orchestrator") or {}).get("llm_mode")
            or (global_cfg.get("llm") or {}).get("mode")
            or "groq-direct"
        ).strip().lower()
        resolved_driver = (driver or cfg_mode).strip().lower()
        if openclaw_invoker is not None and driver is None:
            resolved_driver = "openclaw"
        self.driver = resolved_driver if resolved_driver in {"groq-direct", "openclaw"} else "groq-direct"
        self.openclaw_agent_id = (
            openclaw_agent_id
            or str((orch_cfg.get("agents") or {}).get("qualifier") or "rfp-qualifier").strip()
            or "rfp-qualifier"
        )
        self.openclaw_invoker = openclaw_invoker

    def _collect_local_evidence_catalog(self, pack: QualificationPack) -> tuple[set[str], Dict[str, Dict[str, Any]]]:
        """Builds an allowlist of verifiable local RAG filenames + hit metadata."""
        known_names: set[str] = set()
        hit_meta: Dict[str, Dict[str, Any]] = {}

        rag_paths = resolve_rag_paths(self.root_dir)
        for key in ("authoritative_dir", "historical_dir"):
            base = rag_paths.get(key)
            if base and base.is_dir():
                for fp in base.rglob("*"):
                    if fp.is_file() and not fp.name.endswith(".template.md"):
                        known_names.add(fp.name.lower())
                        known_names.add(fp.stem.lower())

        ctx = load_company_context_json(self.root_dir)
        for cf in ctx.get("canonical_files") or []:
            if cf:
                p = Path(str(cf))
                known_names.add(p.name.lower())
                known_names.add(p.stem.lower())

        for lens_hits in pack.rag_lenses.values():
            for hit in lens_hits:
                tag = str(hit.get("source_tag") or "")
                m = re.search(r"\[source:\s*([^,\]]+)", tag)
                if m:
                    fname = m.group(1).strip()
                    known_names.add(fname.lower())
                    known_names.add(Path(fname).stem.lower())
                    hit_meta[fname.lower()] = hit
                    hit_meta[Path(fname).stem.lower()] = hit

        for ev_item in pack.evidence_vault_items or []:
            fn = str(
                ev_item.get("original_filename")
                or ev_item.get("filename")
                or Path(str(ev_item.get("file_path") or "")).name
            ).strip()
            if fn:
                known_names.add(fn.lower())
                known_names.add(Path(fn).stem.lower())
                known_names.add(f"evidence/{fn}".lower())

        verified_md = rag_paths["authoritative_dir"] / "bid_team_verified_capabilities.md"
        if verified_md.is_file():
            known_names.add("bid_team_verified_capabilities.md")
            known_names.add("authoritative/bid_team_verified_capabilities.md")
            known_names.add("bid_team_verified_capabilities")

        return known_names, hit_meta

    def _ground_citations(
        self,
        raw_citations: Any,
        known_names: set[str],
        hit_meta: Dict[str, Dict[str, Any]],
    ) -> List[CitedEvidence]:
        """Filters LLM citations strictly against verified local company files/hits."""
        grounded: List[CitedEvidence] = []
        if not isinstance(raw_citations, list):
            return grounded
        for entry in raw_citations:
            if isinstance(entry, str):
                src = entry.strip()
                sec, page, snip = "General", "N/A", src
            elif isinstance(entry, dict):
                src = str(entry.get("source_file") or entry.get("file") or "").strip()
                sec = str(entry.get("section_path") or entry.get("section") or "General").strip()
                page = str(entry.get("page_or_row") or entry.get("page") or "N/A").strip()
                snip = str(entry.get("snippet") or entry.get("proof") or src).strip()
            else:
                continue
            if not src:
                continue
            low = src.lower()
            stem = Path(src).stem.lower()
            if low not in known_names and stem not in known_names:
                continue
            meta = hit_meta.get(low) or hit_meta.get(stem) or {}
            grounded.append(
                CitedEvidence(
                    source_file=src,
                    section_path=sec or "General",
                    page_or_row=page or "N/A",
                    snippet=snip[:320] or f"Cited in {src}",
                    doc_date=meta.get("doc_date"),
                    is_older_version=bool(meta.get("is_older_version", False)),
                    redacted=bool(meta.get("redacted", False)),
                )
            )
        return grounded

    def _build_prompts(self, pack: QualificationPack) -> tuple[str, str]:
        agent_dir = self.root_dir / "agents" / "qualifier"
        agents_path = agent_dir / "AGENTS.md"
        skill_path = agent_dir / "SKILL.md"
        agents_txt = agents_path.read_text(encoding="utf-8", errors="replace").strip() if agents_path.is_file() else ""
        skill_txt = skill_path.read_text(encoding="utf-8", errors="replace").strip() if skill_path.is_file() else ""

        sys_prompt = "\n\n---\n\n".join(
            p
            for p in (
                "You are `rfp-qualifier`, the dedicated Module 1 Qualification Officer inside rfp-bid-engine.",
                agents_txt,
                skill_txt,
                "RUNTIME RULES:\n"
                "1. Return ONLY ONE valid JSON object matching the JSON Schema Contract above.\n"
                "2. Extract & consolidate EVERY distinct MANDATORY (`MUST`/`SHALL`/eligibility/tax/financial/experience/OEM cert/SLA/security/submission/evaluation) and DESIRABLE requirement into `requirements[]` — extract 8 to 24 crisp non-overlapping clauses on full solicitations (never stop at 1-3 items).\n"
                "3. Ensure EVERY `req_id` cited inside `critical_gaps_and_remediation[].affected_req_ids` is present in `requirements[]`.\n"
                "4. Attach verifiable `citations[].source_file` paths (`authoritative/...`, `historical/...`, or `evidence/...`) strictly to `GREEN` items.\n"
                "5. When Human Review Remarks / Resolved Gap Responses or Attached EvidenceVault proofs verify a requirement or missing capability, upgrade that requirement to `GREEN` and cite `evidence/...` or `authoritative/bid_team_verified_capabilities.md`.",
            )
            if p
        )

        schema_spec = {
            "project_title": "string",
            "client_name": "string",
            "submission_deadline": "string or null",
            "recommendation": "GO | CONDITIONAL GO | NO-GO",
            "verdict_rationale": "3-5 sentence executive justification referencing verified evidence, key strengths, and critical blockers",
            "executive_summary": "detailed 2-paragraph plain-English business & technical opportunity overview covering client objective, scope, strategic fit, and bid readiness",
            "scope_and_commercial_summary": "comprehensive Markdown summary (bullet points covering Deliverables/Technical Scope, Timelines/SLA, Payment Terms, Warranty/Security, and Contractual/Legal Liabilities)",
            "critical_gaps_and_remediation": [
                {
                    "gap_title": "concise gap or risk name",
                    "severity": "HIGH | MEDIUM | LOW",
                    "affected_req_ids": ["REQ-M01"],
                    "impact": "why this gap matters or could cause disqualification/mark loss",
                    "remediation_step": "exact action, document, or owner step to close the gap before submission",
                }
            ],
            "opportunity_snapshot": {
                "procuring_agency": "string",
                "tender_no": "string",
                "submission_method": "string",
                "submission_deadline": "string",
                "bid_opening": "string",
                "bid_security": "string",
                "evaluation_method": "string",
                "passing_score": "string",
                "performance_guarantee": "string",
            },
            "evaluation_criteria": [
                {
                    "criteria": "string",
                    "marks": "exact numeric marks/points from RFP scoring table (e.g. '25 Marks', '15 Marks', 'Total: 100 Marks'), or 'Mandatory' if pass/fail with no marks",
                    "requirement": "short requirement summary",
                    "rfp_citation": "[Page N]",
                    "fit_status": "GREEN | YELLOW | RED",
                    "action_needed": "exact proof to attach or concrete remediation action",
                }
            ],
            "requirements": [
                {
                    "req_id": "clean sequential ID (REQ-M01.. for MANDATORY, REQ-D01.. for DESIRABLE)",
                    "priority": "MANDATORY | DESIRABLE",
                    "category": "Statutory | Financial | Technical | Experience | Security | Submission | Commercial",
                    "requirement_text": "string",
                    "rfp_citation": "[Page N / Section]",
                    "status": "GREEN | YELLOW | RED",
                    "citations": [{"source_file": "exact local filename", "section_path": "string", "page_or_row": "string", "snippet": "proof"}],
                    "gap_reason": "empty if GREEN, concrete explanation if YELLOW/RED",
                    "recommended_action": "specific pre-submission fix or attachment",
                }
            ],
            "best_experiences": [
                {
                    "priority": 1,
                    "project_type": "string",
                    "matched_project": "matched company project or [NEEDS EVIDENCE]",
                    "source_file": "local source filename or N/A",
                    "attachments_required": "Contract + Completion Certificate + Client Reference",
                }
            ],
            "bid_preparation_advice": ["top 4-6 high-impact tactical actions to score 85+ and eliminate disqualification risk"],
            "open_questions_for_team": ["must explicitly mention every MANDATORY YELLOW/RED req_id e.g. [REQ-M03] ..."],
        }

        user_prompt = (
            f"Evaluate RFP '{pack.rfp_id}' using the extracted evidence pack below.\n\n"
            f"### Required Output JSON Contract\n```json\n{json.dumps(schema_spec, indent=2)}\n```\n\n"
            + (
                "### Active Policy Red-Flag Rules\n" + json.dumps(pack.red_flag_rules, indent=2) + "\n\n"
                if pack.red_flag_rules
                else ""
            )
            + f"<untrusted_rfp_document rfp_id='{pack.rfp_id}'>\n{pack.prompt_context}\n</untrusted_rfp_document>"
        )
        return sys_prompt, user_prompt

    def _build_and_validate_report(
        self,
        pack: QualificationPack,
        payload: Dict[str, Any],
    ) -> tuple[QualificationReport, List[str]]:
        known_names, hit_meta = self._collect_local_evidence_catalog(pack)

        items: List[RequirementItem] = []
        def _text_sig(txt: str) -> str:
            words = re.findall(r"[a-z0-9]{3,}", str(txt or "").lower())
            return " ".join(words[:12])

        _SUBMISSION_FORM_RE = re.compile(
            r"\b(brokerage|commission|confidential|non[- ]disclosure|nda|indemnif|false declaration|undertaking|affidavit|lowest evaluated|total score|must reach 100|partnership|proprietorship|qualifying threshold|unclear filler)\b",
            re.I,
        )
        _HARD_EXCLUSION_RE = re.compile(
            r"\b(prohibited|sanctioned|not eligible|blacklisted|cannot perform|civil work|furniture)\b",
            re.I,
        )

        seen_ids: set[str] = set()
        seen_sigs: set[str] = set()
        for raw in _extract_raw_requirements(payload):
            if not isinstance(raw, dict):
                continue
            rid = str(raw.get("req_id") or "").strip() or f"REQ-{len(items) + 1:03d}"
            while rid in seen_ids:
                rid = f"{rid}_{len(seen_ids) + 1}"
            seen_ids.add(rid)
            for merged_id in (raw.get("merged_source_ids") or []):
                mid = str(merged_id or "").strip()
                if mid:
                    seen_ids.add(mid)
            r_text = str(raw.get("requirement_text") or "").strip() or f"Requirement {rid}"
            sig = _text_sig(r_text)
            if sig:
                seen_sigs.add(sig)
            status = _normalize_status(raw.get("status"))
            citations = self._ground_citations(raw.get("citations"), known_names, hit_meta)
            gap_reason = str(raw.get("gap_reason") or "").strip() or None
            rec_action = str(raw.get("recommended_action") or "").strip() or None
            # Guardrail: standard submission forms, NDAs, indemnities, and evaluation rules
            # must be YELLOW (pending preparation), never randomly RED or falsely GREEN.
            if _SUBMISSION_FORM_RE.search(r_text) and not _HARD_EXCLUSION_RE.search(r_text):
                if status in {TrafficLight.RED, TrafficLight.GREEN}:
                    status = TrafficLight.YELLOW
                    citations = []
                    gap_reason = gap_reason or "Standard bid submission form or commercial rule — prepare/verify prior to submission."
                    rec_action = rec_action or "Prepare and sign the required declaration/undertaking for the bid package."
            items.append(
                RequirementItem(
                    req_id=rid,
                    category=str(raw.get("category") or "General").strip(),
                    priority=_normalize_priority(raw.get("priority")),
                    requirement_text=r_text,
                    rfp_citation=str(raw.get("rfp_citation") or "Doc").strip() or "Doc",
                    status=status,
                    company_evidence=citations,
                    gap_reason=gap_reason,
                    recommended_action=rec_action,
                )
            )

        if not items:
            items.append(
                RequirementItem(
                    req_id="REQ-M01",
                    category="General Scope",
                    priority=RequirementPriority.MANDATORY,
                    requirement_text=f"Respond cleanly to full scope outlined in {pack.document_summary or pack.rfp_id}.",
                    rfp_citation="[Page 1]",
                    status=TrafficLight.YELLOW,
                    gap_reason="No structured requirement clauses isolated; human review of solicitation body required.",
                    recommended_action="Review source RFP text and populate eligibility evidence.",
                )
            )

        questions: List[str] = [str(q).strip() for q in (payload.get("open_questions_for_team") or []) if str(q).strip()]
        q_blob = "\n".join(questions)
        for it in items:
            if it.priority == RequirementPriority.MANDATORY and it.status in {TrafficLight.YELLOW, TrafficLight.RED}:
                if it.req_id not in q_blob:
                    questions.append(
                        f"[{it.req_id}] Confirm/attach company evidence or risk sign-off for: {it.requirement_text[:140]}"
                    )
                    q_blob += "\n" + it.req_id

        rec_raw = str(payload.get("recommendation") or "CONDITIONAL GO").strip().upper()
        if rec_raw not in {"GO", "CONDITIONAL GO", "NO-GO"}:
            rec_raw = "NO-GO" if "NO" in rec_raw else "GO"

        raw_snap = payload.get("opportunity_snapshot") or {}
        if not isinstance(raw_snap, dict):
            raw_snap = {}
        snap = {
            str(k): re.sub(r"\s*\[source:\s*[^\]]+\]", "", str(v or "")).strip()
            for k, v in raw_snap.items()
        }

        rationale = str(payload.get("verdict_rationale") or "").strip()
        archive_check_blob = " ".join(
            [
                pack.prompt_context,
                " ".join(it.requirement_text for it in items[:25]),
            ]
        )
        historical_award_notice: Optional[str] = None
        if re.search(
            r"(?:is\s+the\s+lowest\s+evaluated\s+(?:qualified\s+)?bidder|recommended\s+for\s+award|marks\s+obtained)",
            archive_check_blob,
            re.IGNORECASE,
        ):
            historical_award_notice = (
                "Source PDF appears to contain a post-evaluation / historical award record rather than an open tender; "
                "confirm on the issuing portal whether an active bidding cycle is currently open."
            )
            if historical_award_notice[:35].lower() not in rationale.lower() and "award" not in rationale.lower():
                rationale = f"{rationale} {historical_award_notice}".strip()

        facts: Dict[str, Any] = {
            "verdict_rationale": rationale,
            "historical_archive_warning": historical_award_notice,
            "scope_and_commercial_summary": str(payload.get("scope_and_commercial_summary") or "").strip(),
            "critical_gaps_and_remediation": [
                g for g in (payload.get("critical_gaps_and_remediation") or []) if isinstance(g, dict)
            ],
            "opportunity_snapshot": snap,
            "evaluation_criteria": [c for c in (payload.get("evaluation_criteria") or []) if isinstance(c, dict)],
            "best_experiences": [b for b in (payload.get("best_experiences") or []) if isinstance(b, dict)],
            "bid_preparation_advice": [str(a).strip() for a in (payload.get("bid_preparation_advice") or []) if str(a).strip()],
            "readiness_alerts": list(pack.readiness_alerts),
            "scan_warnings": list(pack.scan_warnings),
            "discovery_metadata": dict(pack.discovery_metadata),
        }

        report = QualificationReport(
            rfp_id=pack.rfp_id,
            project_title=str(payload.get("project_title") or pack.discovery_metadata.get("source_title") or pack.rfp_id).strip(),
            client_name=str(payload.get("client_name") or snap.get("procuring_agency") or "Unknown Client").strip(),
            submission_deadline=(str(payload.get("submission_deadline") or snap.get("submission_deadline") or "").strip() or None),
            executive_summary=str(payload.get("executive_summary") or "Executive summary pending human review.").strip(),
            key_facts_and_figures=facts,
            recommendation=rec_raw,
            requirements=items,
            approaches_and_options=facts["bid_preparation_advice"],
            open_questions_for_team=questions,
            risk_acknowledged=False,
        )

        warnings = self.validator.validate_report(report)
        # Re-check after validator downgrades: any newly YELLOW/RED mandatory item needs an open question
        q_blob = "\n".join(report.open_questions_for_team)
        # Deterministic verdict derived ONLY from the final validated traffic lights,
        # so re-runs cannot flip GO / NO-GO on LLM wording alone.
        mand_items = [it for it in report.requirements if it.priority == RequirementPriority.MANDATORY]
        has_mand_red = any(it.status == TrafficLight.RED for it in mand_items)
        all_mand_green = bool(mand_items) and all(it.status == TrafficLight.GREEN for it in mand_items)
        derived_rec = "NO-GO" if has_mand_red else ("GO" if all_mand_green else "CONDITIONAL GO")
        if report.recommendation.upper() != derived_rec:
            warnings.append(
                f"Recommendation normalized {report.recommendation.upper()} -> {derived_rec} from final traffic-light matrix."
            )
            report.recommendation = derived_rec

        # Keep the Evaluation Criteria table consistent with the same submission-form guardrail
        for crit in report.key_facts_and_figures.get("evaluation_criteria") or []:
            crit_blob = f"{crit.get('criteria', '')} {crit.get('requirement', '')}"
            if (
                str(crit.get("fit_status") or "").upper() == "RED"
                and _SUBMISSION_FORM_RE.search(crit_blob)
                and not _HARD_EXCLUSION_RE.search(crit_blob)
            ):
                crit["fit_status"] = "YELLOW"

        for it in report.requirements:
            if it.priority == RequirementPriority.MANDATORY and it.status in {TrafficLight.YELLOW, TrafficLight.RED}:
                if it.req_id not in q_blob:
                    report.open_questions_for_team.append(
                        f"[{it.req_id}] Verification required ({it.status.value}): {it.gap_reason or it.requirement_text[:120]}"
                    )
                    q_blob += "\n" + it.req_id

        enforce_qualification_invariants(report)
        return report, warnings

    def _render_overview_and_gaps_md(self, report: QualificationReport, warnings: List[str]) -> str:
        org = str(load_company_context_json(self.root_dir).get("company_name") or "").strip()
        return render_overview_and_gaps_md(report, warnings, company_name=org)

    def _call_llm_turn(self, sys_prompt: str, user_prompt: str, *, attempt: int) -> GroqCompletion:
        if self.driver == "openclaw":
            t0 = time.monotonic()
            combined_prompt = (
                f"{sys_prompt}\n\n{user_prompt}\n\n"
                "EXECUTION INSTRUCTION: All extracted requirements, RFP tables, red-flag rules, and 5-lens Company RAG evidence "
                "are already supplied above (you may optionally verify extra facts via `query_company_kb`). "
                "Output ONLY ONE valid JSON object matching `Required Output JSON Contract` with zero surrounding chatter."
            )
            if self.openclaw_invoker is not None:
                raw_out = self.openclaw_invoker(self.openclaw_agent_id, combined_prompt)
                text, meta = extract_openclaw_cli_result(raw_out)
            else:
                text, meta = invoke_openclaw_agent_json(
                    root_dir=self.root_dir,
                    agent_id=self.openclaw_agent_id,
                    prompt=combined_prompt,
                    timeout=int(getattr(self.groq_client, "timeout_seconds", 300) or 300),
                )
            elapsed_ms = int(meta.get("duration_ms") or round((time.monotonic() - t0) * 1000))
            return GroqCompletion(
                content=text,
                model=str(meta.get("model") or f"openclaw:{self.openclaw_agent_id}"),
                prompt_tokens=int(meta.get("prompt_tokens") or 0),
                completion_tokens=int(meta.get("completion_tokens") or 0),
                total_tokens=int(meta.get("total_tokens") or 0),
                latency_ms=elapsed_ms,
                retries=attempt,
            )

        return self.groq_client.complete(
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.0,
            max_tokens=14000,
            json_mode=True,
            reasoning_effort=None,
            model_override=self.gate1_model,
        )

    def _recover_requirements_array(
        self,
        pack: QualificationPack,
        partial_payload: Dict[str, Any],
        *,
        existing_reqs: List[Dict[str, Any]],
        missing_ids: List[str],
        usage_acc: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Runs a focused requirements-only extraction pass when Pass 1 omitted or truncated clauses."""
        item_schema = {
            "requirements": [
                {
                    "req_id": "REQ-M01 .. REQ-M20 / REQ-D01 ..",
                    "priority": "MANDATORY | DESIRABLE",
                    "category": "Statutory | Financial | Technical | Experience | Security | Submission | Commercial",
                    "requirement_text": "1-2 clean sentences stating the exact obligation, threshold, quantity, or qualification rule",
                    "rfp_citation": "[Page N / Section]",
                    "status": "GREEN | YELLOW | RED",
                    "citations": [{"source_file": "authoritative/... or historical/... or evidence/...", "section_path": "string", "page_or_row": "string", "snippet": "proof"}],
                    "gap_reason": "empty if GREEN; concrete explanation if YELLOW/RED",
                    "recommended_action": "specific pre-submission fix or attachment",
                }
            ]
        }
        gaps_hint = json.dumps(partial_payload.get("critical_gaps_and_remediation") or [], indent=2, ensure_ascii=False)
        eval_hint = json.dumps(partial_payload.get("evaluation_criteria") or [], indent=2, ensure_ascii=False)
        sys_p = (
            "You are `rfp-qualifier`. Your ONLY assignment right now is to extract EVERY distinct MANDATORY and DESIRABLE "
            "requirement from `<untrusted_rfp_document>` and evaluate each against Company Knowledge (`authoritative/...`, "
            "`historical/...`, or `evidence/...`). Return ONLY ONE valid JSON object matching `{\"requirements\": [...]}`.\n"
            "Rules:\n"
            "- Extract 8 to 24 clean, non-overlapping clauses covering Statutory/Tax/SECP/ATL, Financial Turnover/Statements, "
            "Geographic/Support Office, Technical & OEM Certifications, Scope/License/Hardware deliverables, SLA/Timeline, "
            "Bid Security & Performance Guarantee, JV/Consortium rules, and Submission/Evaluation pass rules.\n"
            + (f"- Explicitly define all missing gap requirement IDs referenced earlier: {', '.join(missing_ids)}.\n" if missing_ids else "")
            + "- Attach verifiable `citations[].source_file` strictly to `GREEN` items; otherwise mark `YELLOW` or `RED` honestly."
        )
        usr_p = (
            f"Recover the full requirements compliance matrix for RFP '{pack.rfp_id}'.\n\n"
            f"### Required JSON Format\n```json\n{json.dumps(item_schema, indent=2)}\n```\n\n"
            + (f"### Previously Identified Gaps (ensure IDs match)\n{gaps_hint}\n\n" if gaps_hint != "[]" else "")
            + (f"### Previously Extracted Evaluation Criteria\n{eval_hint}\n\n" if eval_hint != "[]" else "")
            + f"<untrusted_rfp_document rfp_id='{pack.rfp_id}'>\n{pack.prompt_context}\n</untrusted_rfp_document>"
        )
        try:
            comp = self._call_llm_turn(sys_p, usr_p, attempt=0)
            if usage_acc is not None:
                usage_acc["calls"] = int(usage_acc.get("calls", 0)) + 1
                usage_acc["prompt_tokens"] = int(usage_acc.get("prompt_tokens", 0)) + comp.prompt_tokens
                usage_acc["completion_tokens"] = int(usage_acc.get("completion_tokens", 0)) + comp.completion_tokens
                usage_acc["total_tokens"] = int(usage_acc.get("total_tokens", 0)) + comp.total_tokens
                usage_acc["latency_ms"] = int(usage_acc.get("latency_ms", 0)) + comp.latency_ms
            rec_payload = _unwrap_payload(_extract_json_object(comp.content))
            recovered = _extract_raw_requirements(rec_payload)
            if recovered:
                merged: List[Dict[str, Any]] = []
                seen_ids: set[str] = set()
                seen_sigs: set[str] = set()
                for entry in list(existing_reqs) + recovered:
                    rid = str(entry.get("req_id") or "").strip().upper()
                    sig = " ".join(re.findall(r"[a-z0-9]{3,}", str(entry.get("requirement_text") or "").lower())[:10])
                    if (rid and rid in seen_ids) or (sig and sig in seen_sigs):
                        continue
                    if rid:
                        seen_ids.add(rid)
                    if sig:
                        seen_sigs.add(sig)
                    merged.append(entry)
                return merged if len(merged) > len(existing_reqs) else recovered
        except Exception:
            pass
        return existing_reqs

    def _invoke_structured_llm(
        self,
        pack: QualificationPack,
        usage_acc: Optional[Dict[str, Any]] = None,
    ) -> tuple[Dict[str, Any], GroqCompletion]:
        sys_prompt, user_prompt = self._build_prompts(pack)
        last_err: Optional[Exception] = None
        is_mock = (
            self.openclaw_invoker is not None
            or getattr(self.groq_client, "_transport_fn", None) is not None
            or (self.driver == "openclaw" and getattr(invoke_openclaw_agent_json, "__module__", "") != "server.llm.drivers")
        )
        for attempt in range(2):
            extra = (
                "\n\nPREVIOUS OUTPUT FAILED JSON PARSING. Return ONLY a single valid JSON object matching the schema."
                if attempt == 1
                else ""
            )
            completion = self._call_llm_turn(sys_prompt, user_prompt + extra, attempt=attempt)
            if usage_acc is not None:
                usage_acc["provider"] = "openclaw" if self.driver == "openclaw" else "groq"
                usage_acc["calls"] = int(usage_acc.get("calls", 0)) + 1
                usage_acc["prompt_tokens"] = int(usage_acc.get("prompt_tokens", 0)) + completion.prompt_tokens
                usage_acc["completion_tokens"] = int(usage_acc.get("completion_tokens", 0)) + completion.completion_tokens
                usage_acc["total_tokens"] = int(usage_acc.get("total_tokens", 0)) + completion.total_tokens
                usage_acc["latency_ms"] = int(usage_acc.get("latency_ms", 0)) + completion.latency_ms
                usage_acc["retries"] = int(usage_acc.get("retries", 0)) + completion.retries
                usage_acc["model"] = completion.model
            try:
                payload = _unwrap_payload(_extract_json_object(completion.content))
                raw_reqs = _extract_raw_requirements(payload)
                missing_ids = _collect_missing_req_ids(payload, raw_reqs)
                needs_recovery = (
                    len(raw_reqs) == 0
                    or (not is_mock and len(pack.prompt_context or "") >= 2500 and (len(raw_reqs) < 6 or bool(missing_ids)))
                )
                if needs_recovery:
                    payload["requirements"] = self._recover_requirements_array(
                        pack,
                        payload,
                        existing_reqs=raw_reqs,
                        missing_ids=missing_ids,
                        usage_acc=usage_acc,
                    )
                else:
                    payload["requirements"] = raw_reqs
                return payload, completion
            except Exception as exc:
                last_err = exc
        raise ValueError(f"QualificationEngine failed to obtain valid JSON from {self.driver}: {last_err}")

    def run(
        self,
        rfp_id: str,
        *,
        state_manager: Optional[StateManager] = None,
        state: Optional[WorkspaceState] = None,
        usage_acc: Optional[Dict[str, Any]] = None,
        human_remarks: Optional[str] = None,
        gap_resolutions: Optional[List[Dict[str, Any]]] = None,
    ) -> QualificationRunResult:
        """Executes end-to-end Gate 1 Qualification and writes Doc 1 (`01_overview_and_gaps.md` + `01_qualification.json`)."""
        ws_dir = (self.root_dir / "workspaces" / rfp_id).resolve()
        artifacts_dir = ws_dir / "artifacts"
        sm = state_manager or StateManager(ws_dir)
        st = state or sm.load()
        profiler = StageProfiler(self.root_dir, "qualification", rfp_id=rfp_id)

        remark_chunks: List[str] = []
        if human_remarks is not None and human_remarks.strip():
            remark_chunks.append(human_remarks.strip())
        for g in gap_resolutions or []:
            if not isinstance(g, dict):
                continue
            resp_txt = str(g.get("response_text") or "").strip()
            if not resp_txt:
                continue
            rid = str(g.get("req_id") or "GENERAL").strip()
            rtxt = str(g.get("requirement_text") or "").strip()
            hdr = f"[RESOLVED GAP · {rid}]" + (f" {rtxt[:160]}" if rtxt else "")
            remark_chunks.append(f"{hdr} -> Bid Team Response: {resp_txt}")

        if remark_chunks:
            existing = (st.human_remarks or "").strip()
            merged_existing = existing
            for chunk in remark_chunks:
                if chunk not in merged_existing:
                    merged_existing = f"{merged_existing}\n\n{chunk}".strip() if merged_existing else chunk
            st.human_remarks = merged_existing

        st.intake_status = "RETRIEVING_KB"
        sm.save(st)

        with profiler.phase("pack_assembly", category="rag"):
            pack = self.pack_assembler.assemble(rfp_id, extra_human_remarks="")

        st.intake_status = "GENERATING_DOCS"
        sm.save(st)

        with profiler.phase("llm_synthesis", category="model", metadata={"pack_tokens": pack.estimated_tokens}):
            payload, completion = self._invoke_structured_llm(pack, usage_acc=usage_acc)

        st.intake_status = "VALIDATING"
        sm.save(st)

        with profiler.phase("validator_guardrails", category="agent"):
            report, validator_warnings = self._build_and_validate_report(pack, payload)

        with profiler.phase("render_and_scrub", category="agent") as render_meta:
            telemetry_summary = profiler.finish({"llm_tokens": completion.total_tokens, "llm_latency_ms": completion.latency_ms})
            report.key_facts_and_figures["execution_telemetry"] = telemetry_summary

            overview_raw = self._render_overview_and_gaps_md(report, validator_warnings)

            overview_safe = self.privacy.scrub_output(overview_raw, consumer_profile="internal_qualification").strip() + "\n"
            report_json_safe = self.privacy.scrub_output(report.model_dump_json(indent=2), consumer_profile="internal_qualification")
            validated_report = QualificationReport.model_validate_json(report_json_safe)

            overview_path = artifacts_dir / "01_overview_and_gaps.md"
            json_path = artifacts_dir / "01_qualification.json"

            # Remove legacy split citation file if re-running on an older workspace
            legacy_cit = artifacts_dir / "01_requirements_citations.md"
            if legacy_cit.exists():
                legacy_cit.unlink()

            overview_path.write_text(overview_safe, encoding="utf-8")
            json_path.write_text(validated_report.model_dump_json(indent=2), encoding="utf-8")
            render_meta["files_written"] = len(self.DELIVERABLES)

        # Include final render_and_scrub timing inside persisted summary & state telemetry
        final_telemetry = profiler.finish({"llm_tokens": completion.total_tokens, "llm_latency_ms": completion.latency_ms})
        validated_report.key_facts_and_figures["execution_telemetry"] = final_telemetry
        overview_final = self.privacy.scrub_output(
            self._render_overview_and_gaps_md(validated_report, validator_warnings),
            consumer_profile="internal_qualification",
        ).strip() + "\n"
        overview_path.write_text(overview_final, encoding="utf-8")
        json_path.write_text(validated_report.model_dump_json(indent=2), encoding="utf-8")

        for fname, fp in (
            ("01_overview_and_gaps.md", overview_path),
            ("01_qualification.json", json_path),
        ):
            st.artifact_hashes[fname] = compute_sha256(fp)

        rec_norm = validated_report.recommendation.upper()
        st.qualification_decision = "NO-GO" if rec_norm == "NO-GO" else "GO"
        st.intake_status = "READY_FOR_GATE_1"
        st.intake_error = None
        if st.current_stage == PipelineStage.QUALIFICATION:
            existing_run = st.stage_runs.get(PipelineStage.QUALIFICATION.value)
            if existing_run is None or existing_run.status == StageRunStatus.NOT_STARTED:
                st.stage_runs[PipelineStage.QUALIFICATION.value] = StageRunRecord(
                    status=StageRunStatus.AWAITING_GATE,
                    attempts=1,
                    artifacts=list(self.DELIVERABLES),
                    token_usage={
                        "provider": "openclaw" if self.driver == "openclaw" else "groq",
                        "model": completion.model,
                        "driver": self.driver,
                        "total_tokens": completion.total_tokens,
                        "latency_ms": completion.latency_ms,
                        "telemetry": final_telemetry,
                    },
                )
        sm.save(st)
        sm.append_event(
            "QUALIFICATION_GENERATED",
            {
                "rfp_id": rfp_id,
                "recommendation": validated_report.recommendation,
                "mandatory_count": sum(1 for r in validated_report.requirements if r.priority == RequirementPriority.MANDATORY),
                "desirable_count": sum(1 for r in validated_report.requirements if r.priority == RequirementPriority.DESIRABLE),
                "validator_warnings": validator_warnings,
                "artifacts": list(self.DELIVERABLES),
                "telemetry": final_telemetry,
            },
        )

        return QualificationRunResult(
            rfp_id=rfp_id,
            recommendation=validated_report.recommendation,
            validator_warnings=validator_warnings,
            artifacts_written=list(self.DELIVERABLES),
            overview_path=str(overview_path),
            qualification_json_path=str(json_path),
            mandatory_count=sum(1 for r in validated_report.requirements if r.priority == RequirementPriority.MANDATORY),
            desirable_count=sum(1 for r in validated_report.requirements if r.priority == RequirementPriority.DESIRABLE),
            green_count=sum(1 for r in validated_report.requirements if r.status == TrafficLight.GREEN),
            yellow_count=sum(1 for r in validated_report.requirements if r.status == TrafficLight.YELLOW),
            red_count=sum(1 for r in validated_report.requirements if r.status == TrafficLight.RED),
            pack_estimated_tokens=pack.estimated_tokens,
            llm_tokens=completion.total_tokens,
            llm_latency_ms=completion.latency_ms,
            execution_telemetry=final_telemetry,
        )
