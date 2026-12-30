"""Gate 1 Qualification & Go/No-Go Engine (`engines/qualifier/core/engine.py`).

Mandatory-first extraction from the whole RFP, then the decision:
  1. Extract: every page window of the `QualificationPack` in parallel -> requirements, clauses, evaluation criteria and
     key facts, each with the RFP's own words.
  2. Verify and complete (code, plus at most one call): every quote is looked up in the RFP (verified, closest match
     kept and flagged, or dropped and listed); duplicates across windows merged; the completeness net sends obligation
     lines no item covers, quotes not found and missing key facts to one second look.
  3. Decide: statuses against company knowledge (criteria are checked locally against company facts: MET -> GREEN,
     NOT_MET -> RED, UNKNOWN -> YELLOW; other GREEN items must cite an evidence card or uploaded proof) and the overview,
     in one call (or parallel status batches plus one overview call on very long tenders).
  4. Verdict by code (`verdict_for`: NO-GO only for an unmet eligibility gate, see validator.py); `QualificationValidator` applies red flags; the privacy scrub runs on all
     output. Writes `01_overview_and_gaps.md` and `01_qualification.json`.
`preliminary()` gives a fast first verdict from the most relevant pages while the tender is still being read.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel, Field

from engines.knowledge import Knowledge
from engines.qualifier.core.context_pack import PROFILE, QualificationPack, QualificationPackAssembler, rfp_windows
from engines.qualifier.core.renderer import render_overview_and_gaps_md
from engines.qualifier.core.sources import NOT_STATED, NOT_STATED_RE, Sources, dedupe_by_text, text_overlap
from engines.qualifier.core.validator import (QualificationValidator, enforce_qualification_invariants, gate_for,
                                              needs_team_question, verdict_for)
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
from server.llm.groq_client import (DEFAULT_VISION_MODEL, GroqClient, GroqCompletion, llm_context, llm_settings,
                                    parse_json_object, resolve_groq_model, run_parallel)
from server.shared.telemetry import StageProfiler

# How the LLM expresses eligibility checks; the company values never reach it (see engines/knowledge/facts.py).
CRITERIA_RULE_FACTS = (
    "For every requirement the Company Fact Catalog can answer (registrations, certifications, turnover and other "
    "financial thresholds, counts of comparable projects, capabilities), write `criteria` using ONLY fact names from the "
    "catalog. Forms: {\"fact\": \"registration:<code>\", \"test\": \"held\"} | {\"fact\": \"registration:<code>\", \"test\": "
    "\"valid_on\", \"date\": \"YYYY-MM-DD\"} | {\"facts\": \"financial:<metric>:*\", \"aggregate\": \"avg|sum|min|max|latest\", "
    "\"last\": N, \"op\": \">=\", \"value\": number, \"unit\": \"PKR\"} | {\"facts\": \"project:*\", \"aggregate\": \"count\", "
    "\"op\": \">=\", \"value\": N, \"where\": {\"capability_ids\": [...], \"client.type\": [...], \"status\": [...], "
    "\"min_value\": {\"amount\": number, \"currency\": \"PKR\"}, \"since\": \"YYYY-MM-DD\"}}. These are checked locally "
    "and decide the status, so your own status for them is only a guess. Criteria rules: copy fact names exactly as "
    "the catalog spells them; add a `where` condition only when the requirement states it (e.g. status [\"completed\"] "
    "only if it says completed; otherwise leave status out); write amounts in the currency the requirement states and "
    "never convert currencies; if a requirement asks for a registration or certification the catalog does not list, "
    "still write {\"fact\": \"registration:<short_code>\", \"test\": \"held\"} so it is reported as not recorded."
)
CRITERIA_RULE_CARDS = (
    "For other requirements, cite company evidence by card id from `Company Evidence Cards` (e.g. \"projects:P-012\"). "
    "GREEN needs a criterion or a cited card or proof; otherwise use YELLOW (unknown) or RED (clear mismatch)."
)
CRITERIA_RULES = f"4. {CRITERIA_RULE_FACTS}\n5. {CRITERIA_RULE_CARDS}\n"  # numbered after a prompt's rules 1-3
REQUIREMENT_SCHEMA = {
    "req_id": "clean sequential ID (REQ-M01.. for MANDATORY, REQ-D01.. for DESIRABLE)",
    "priority": "MANDATORY | DESIRABLE",
    "gate": "MANDATORY only: true only for a pass/fail eligibility test of the bidder itself (registration, turnover, "
            "experience, certifications held, authorisations, declarations); false for submission documents, commercial "
            "terms and the scope, technical or service requirements",
    "category": "Statutory | Financial | Experience | Technical | Security | Service levels | Submission | Commercial",
    "requirement_text": "1-2 clean sentences stating the exact obligation, threshold, quantity, or qualification rule",
    "rfp_quote": "the RFP's own words for this requirement, copied character for character (one or two sentences); never reworded",
    "description": "plain-English explanation in 1-2 sentences: what the RFP asks and what the bid team must do or provide",
    "rfp_citation": "[Page N / Section]",
    "status": "GREEN | YELLOW | RED",
    "criteria": [{"fact": "registration:fbr_ntn", "test": "held"}],
    "citations": ["card id such as projects:P-012, or evidence/<uploaded file name>"],
    "gap_reason": "empty if GREEN, concrete explanation if YELLOW/RED",
    "recommended_action": "specific pre-submission fix or attachment",
}


EXTRACT_ITEM_SCHEMA = {k: REQUIREMENT_SCHEMA[k] for k in (
    "priority", "gate", "category", "requirement_text", "rfp_quote", "description", "rfp_citation")}
STATUS_ITEM_SCHEMA = {k: REQUIREMENT_SCHEMA[k] for k in (
    "req_id", "status", "criteria", "citations", "gap_reason", "recommended_action")}
SNAPSHOT_SCHEMA = {
    "procuring_agency": "string",
    "tender_no": "string",
    "submission_method": "string",
    "submission_deadline": "string",
    "bid_opening": "string",
    "bid_security": "amount of the bid security (also called earnest money), as stated",
    "evaluation_method": "string",
    "passing_score": "string",
    "performance_guarantee": "string",
    "bid_security_form": "the forms the RFP accepts for bid security / earnest money (pay order, banker's cheque, call "
                         "deposit receipt, demand / bank draft, bank guarantee, bid securing declaration …), as stated",
    "bid_security_in_favor_of": "who the bid security is made out to, exactly as the RFP names the payee",
    "bid_security_submission": "how the bid security / earnest money is submitted, as the RFP states it: which envelope, "
                               "original or scanned copy / upload, validity period, return or forfeiture",
    "pre_bid_meeting": "date, time and venue of the pre-bid meeting / conference exactly as the RFP states them",
    "joint_venture": "'Allowed' or 'Not allowed', then the RFP's conditions (e.g. lead partner, maximum members, joint liability)",
    "clarification_deadline": "last date and time (and channel) for bidders' questions / clarification requests",
    "bid_validity": "how long bids must stay valid (e.g. 90 days from the submission deadline)",
    "delivery_timeline": "delivery / completion period (e.g. 8-10 weeks from the purchase order)",
    "warranty": "warranty periods as stated, per item if the RFP splits them",
    "payment_terms": "payment terms: currency, taxes included or not, advance payment, milestones",
    "site_visit": "site visit / survey: mandatory or optional, when and how, and the certificate to attach",
    "bidding_procedure": "bidding procedure, e.g. 'Single Stage, One Envelope' or 'Single Stage, Two Envelope'",
}
# facts stated in parts across the RFP: distinct supported statements are joined
COMPOUND_FACTS = {"bid_security_submission", "joint_venture", "pre_bid_meeting"}
MAJOR_ITEM_SCHEMA = {"item": "what is supplied, e.g. '20 kVA three-phase UPS'", "quantity": "as stated, e.g. '9' or '1 lot'"}
FACT_OWNERS = ("Finance", "Accounts", "Technical", "Business development", "Legal", "Management")
# Who decides a scored criterion's marks: company facts (code checks each band), evidence cards (the model's count),
# or the proposal itself (methodology, plans: not knowable before writing it).
SCORED_BY = ("facts", "evidence", "proposal")
EVALUATION_RULE = (
    "`evaluation_fit`: one per evaluation criterion, by its `n`, judged against the company sections. For a criterion "
    "with marks, `scored_by` says what decides them: 'facts' when the Company Fact Catalog does (turnover, "
    "certifications, registrations, counts of comparable projects): then write `bands`, every band of the RFP's "
    "scoring with its marks and the criteria that earn it (the forms above), highest first; 'evidence' when evidence "
    "cards do (e.g. team CVs, specific projects): then `score` is the marks those cards earn under the RFP's bands, "
    "with the cards named in `basis`; 'proposal' when the marks depend on what the proposal will write (methodology, "
    "work plan, presentation, training plan). Pass/fail criteria need only `fit_status`.")
CLAUSE_SCHEMA = {
    "title": "short name of the clause, e.g. 'Bid security', 'Liquidated damages', 'Payment terms'",
    "category": "Bid security | Performance security | Payment | Penalties | Warranty | Termination | Liability | "
                "Disputes & law | Confidentiality & IP | Validity | Taxes | Insurance | Other",
    "rfp_quote": "the clause's own words copied character for character from the RFP (the key 1-3 sentences)",
    "rfp_citation": "[Page N / Clause]",
    "description": "plain-English explanation in 1-3 sentences: what it obliges us to do, what it costs or risks, and "
                   "anything to negotiate or clarify",
}
CRITERION_SCHEMA = {
    "criteria": "string",
    "marks": "exact numeric marks/points from the RFP scoring table (e.g. '25 Marks'), or 'Mandatory' if pass/fail",
    "requirement": "short requirement summary",
    "rfp_citation": "[Page N]",
}
GAP_SCHEMA = {
    "gap_title": "concise gap or risk name",
    "kind": "blocker | action | risk | decision",
    "severity": "HIGH | MEDIUM | LOW",
    "affected_req_ids": ["REQ-M01"],
    "impact": "why this gap matters or could cause disqualification/mark loss",
    "remediation_step": "exact action, document, or owner step to close the gap before submission",
}
OVERVIEW_SCHEMA = {
    "project_title": "string",
    "client_name": "string",
    "verdict_rationale": "one sentence, at most 30 words: the deciding reason for bidding or not",
    "executive_summary": "one paragraph, 4-6 sentences: who the client is and what they want (the modules or lots by name), "
                         "the key integrations or sites, how bids are evaluated, where the company fits, and the main "
                         "qualification or delivery challenge",
    "scope_and_commercial_summary": "Markdown bullet points covering Deliverables/Technical Scope, Timelines/SLA, Payment Terms, "
                                    "Warranty/Security, and Contractual/Legal Liabilities",
    "critical_gaps_and_remediation": [GAP_SCHEMA],
    "evaluation_fit": [{"n": 0, "fit_status": "GREEN | YELLOW | RED",
                        "scored_by": " | ".join(SCORED_BY),
                        "bands": [{"marks": 0, "criteria": ["criterion forms as in the rules"]}],
                        "score": "number: marks earned (scored_by evidence only)",
                        "basis": "at most 15 words: the company evidence used, or what is missing",
                        "action_needed": "exact proof to attach or concrete remediation action"}],
    "best_experiences": [{
        "priority": 1,
        "project_type": "string",
        "matched_project": "matched company project or [NEEDS EVIDENCE]",
        "source_file": "evidence card id (e.g. projects:P-012) or N/A",
        "attachments_required": "Contract + Completion Certificate + Client Reference",
    }],
    "bid_preparation_advice": ["top 4-6 high-impact tactical actions to score 85+ and eliminate disqualification risk"],
    "open_questions_for_team": ["what the bid team must confirm or decide before submission"],
    "fact_actions": {"<key fact key>": {"action": "one concrete next step for the bid team, e.g. 'Arrange the original pay "
                                                  "order before the deadline'",
                                        "owner": " | ".join(FACT_OWNERS)}},
}
QUOTE_RULE = ("`rfp_quote` is copied word for word from the RFP: no rewording, no merging of separate sentences, no added "
              "words. Code checks every quote against the RFP.")
GAP_KIND_RULE = ("Gap `kind`: `blocker` ONLY when the bid would be rejected or disqualified unless it is fixed; `action` for "
                 "a task to complete before submission (obtain, attach, confirm a document or figure); `risk` for something "
                 "that could cost marks or cause trouble later; `decision` for a choice the team must make.")


class OutputCutOff(ValueError):
    """The model stopped at its output cap: the reply is incomplete and is never used as an answer."""


def _json_block(title: str, value: Any) -> str:
    return f"### {title}\n```json\n{json.dumps(value, ensure_ascii=False)}\n```"


def _requirement_lines(items: List[Dict[str, Any]]) -> str:
    """Requirements as one line each ("REQ-M01 · MANDATORY · Financial — text"): about a third of the tokens of the
    same list as JSON, which matters when every status batch and the overview carry it."""
    return "\n".join(f"{r['req_id']} · {_level(r)} · {r.get('category') or 'General'} — {r['requirement_text']}"
                     for r in items)


def _level(item: Dict[str, Any]) -> str:
    """ELIGIBILITY (a pass/fail gate), MANDATORY (scope) or DESIRABLE, for prompts and lists."""
    if str(item.get("priority") or "").upper() != "MANDATORY":
        return "DESIRABLE"
    return "ELIGIBILITY" if gate_for(item.get("category"), item.get("gate")) else "MANDATORY"


def _merge_usage(acc: Optional[Dict[str, Any]], comp: GroqCompletion, lock: threading.Lock) -> None:
    """Adds one call's tokens and time to a run's usage (calls run in parallel)."""
    if acc is None:
        return
    with lock:
        acc["provider"], acc["model"] = "groq", comp.model
        for key, value in (("calls", 1), ("prompt_tokens", comp.prompt_tokens), ("completion_tokens", comp.completion_tokens),
                           ("total_tokens", comp.total_tokens), ("latency_ms", comp.latency_ms), ("retries", comp.retries)):
            acc[key] = int(acc.get(key, 0)) + int(value or 0)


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


def verdict_from_statuses(mandatory_statuses: Iterable[Any]) -> str:
    """The preliminary verdict from its eligibility items (that check lists gates only): any RED -> NO-GO; GO only
    when every item is GREEN; otherwise (or when none was found) CONDITIONAL GO. The final verdict is `verdict_for`."""
    lights = [str(getattr(s, "value", s)).strip().upper() for s in mandatory_statuses]
    if "RED" in lights:
        return "NO-GO"
    return "GO" if lights and all(light == "GREEN" for light in lights) else "CONDITIONAL GO"


_STANDARD_FORM_RE = re.compile(
    r"\b(brokerage|commission|confidential|non[- ]disclosure|nda|indemnif|false declaration|undertaking|affidavit|lowest "
    r"evaluated|total score|must reach 100|partnership|proprietorship|qualifying threshold|unclear filler)\b", re.I)
_HARD_EXCLUSION_RE = re.compile(r"\b(prohibited|sanctioned|not eligible|blacklisted|cannot perform|civil work|furniture)\b", re.I)
_AWARD_RECORD_RE = re.compile(
    r"is\s+the\s+lowest\s+evaluated\s+(?:qualified\s+)?bidder|recommended\s+for\s+award|marks\s+obtained", re.I)


def _is_standard_form(text: str) -> bool:
    """A submission form, declaration or evaluation rule the bid team prepares (not an eligibility test)."""
    return bool(_STANDARD_FORM_RE.search(text)) and not _HARD_EXCLUSION_RE.search(text)


def _fact_actions(raw: Any, snapshot: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """The overview's next step per key fact, kept only for real key facts, with an owner from FACT_OWNERS (or none)."""
    out: Dict[str, Dict[str, str]] = {}
    owners = {o.lower(): o for o in FACT_OWNERS}
    for key, entry in (raw or {}).items() if isinstance(raw, dict) else []:
        if key not in SNAPSHOT_SCHEMA or not isinstance(entry, dict):
            continue
        action = re.sub(r"\s+", " ", str(entry.get("action") or "")).strip()[:220]
        if action:
            out[key] = {"action": action, "owner": owners.get(str(entry.get("owner") or "").strip().lower(), "")}
    return out


def _number(value: Any) -> Optional[float]:
    """The first number in a value ('20', '25 Marks', 15.5); None for none (e.g. 'Mandatory', 'Pass/Fail')."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    return float(match.group()) if match else None


def _gate_of(raw: Dict[str, Any]) -> Optional[bool]:
    """A MANDATORY requirement's gate flag as the model gave it (True / False); None when it gave none (it then counts
    as a gate: the strict side) and for DESIRABLE items."""
    if _normalize_priority(raw.get("priority")) != RequirementPriority.MANDATORY:
        return None
    value = raw.get("gate")
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    return True if text in {"true", "yes", "1"} else False if text in {"false", "no", "0"} else None


def _ensure_open_questions(report: QualificationReport) -> None:
    """Every MANDATORY YELLOW or RED requirement is named in the questions for the team."""
    named = "\n".join(report.open_questions_for_team)
    for it in report.requirements:
        if needs_team_question(it) and it.req_id not in named:
            report.open_questions_for_team.append(
                f"[{it.req_id}] Verification required ({it.status.value}): {it.gap_reason or it.requirement_text[:120]}")
            named += "\n" + it.req_id


_POINTER_RE = re.compile(r"\b(specified|given|stated|defined|mentioned|provided|prescribed)\s+in\b|\bas per\b|\brefer(red)? to\b"
                         r"|\bsee (the )?(bid data sheet|bds|scc|gcc|section|clause)\b", re.I)
_WINDOW_REMARK_RE = re.compile(r"[^.;]*\b(this|the) (window|pages?)\b[^.;]*[.;]?", re.I)


def _clean_fact(value: Any) -> str:
    """A key fact as stated: no source tags, no remarks about the window it came from."""
    value = re.sub(r"\s*\[source:\s*[^\]]+\]", "", str(value or ""))
    return _WINDOW_REMARK_RE.sub("", value).strip(" ;,.") if _WINDOW_REMARK_RE.search(value) else value.strip()


def _fact_strength(value: str, match_rank: int) -> Tuple[int, ...]:
    """How well a stated fact is supported (lower is better): a quote found in the RFP first, then a concrete value
    over a pointer to another section ('as per the BDS'), then one with figures or dates."""
    return (match_rank == 2, bool(_POINTER_RE.search(value)), match_rank, not re.search(r"\d", value))


def _drop_settled_gaps(report: QualificationReport) -> None:
    """Prunes GREEN req_ids from gaps and drops gaps whose requirements all ended GREEN."""
    green = {it.req_id.upper() for it in report.requirements if it.status == TrafficLight.GREEN}
    facts = report.key_facts_and_figures
    kept: List[Dict[str, Any]] = []
    for g in facts.get("critical_gaps_and_remediation") or []:
        if not isinstance(g, dict):
            continue
        raw_ids = g.get("affected_req_ids") or []
        if raw_ids:
            remaining = [rid for rid in raw_ids if str(rid).strip().upper() not in green]
            if not remaining:
                continue
            kept.append({**g, "affected_req_ids": remaining})
        else:
            kept.append(g)
    facts["critical_gaps_and_remediation"] = kept


PRELIMINARY_ITEM_SCHEMA = {k: REQUIREMENT_SCHEMA[k] for k in (
    "req_id", "category", "requirement_text", "rfp_quote", "rfp_citation", "status", "criteria", "citations", "gap_reason")}


class QualificationRunResult(BaseModel):
    """Structured telemetry & file locations returned by `QualificationEngine.run()`."""

    rfp_id: str
    recommendation: str
    validator_warnings: List[str] = Field(default_factory=list)
    artifacts_written: List[str] = Field(default_factory=list)
    overview_path: str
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
    """Gate 1: mandatory-first extraction from every page, verification, statuses, overview, verdict by code."""

    DELIVERABLES: Tuple[str, str] = (
        "01_overview_and_gaps.md",
        "01_qualification.json",
    )

    def __init__(
        self,
        root_dir: Path | str,
        *,
        groq_client: Optional[GroqClient] = None,
        knowledge: Optional[Knowledge] = None,
    ) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.gate1_model = resolve_groq_model(self.root_dir, "gate1_qualifier", DEFAULT_VISION_MODEL)
        self.groq_client = groq_client or GroqClient(self.root_dir, model=self.gate1_model)
        self.pack_assembler = QualificationPackAssembler(self.root_dir, knowledge=knowledge, groq_client=self.groq_client)
        self.validator = QualificationValidator(self.root_dir, knowledge=knowledge)
        cfg = self.pack_assembler.cfg
        self.llm_cfg: Dict[str, Any] = cfg.get("llm") or {}
        self.verdict_cfg: Dict[str, Any] = cfg.get("verdict") or {}
        self.extract_cfg: Dict[str, Any] = cfg.get("extraction") or {}
        self._usage_lock = threading.Lock()

    def _ask_json(self, system: str, user: str, *, max_tokens: int, step: str,
                  usage: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """One JSON call to the Gate 1 model, asked once more if the reply is not valid JSON; its usage is added to
        `usage` (safe from parallel calls) and it is tagged `step` in the call ledger."""
        last = ""
        for attempt in range(2):
            with llm_context(step=step):
                comp = self.groq_client.complete(
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                    temperature=float(self.llm_cfg.get("temperature", 0.0)), max_tokens=max_tokens, json_mode=True,
                    reasoning_effort=None, model_override=self.gate1_model)
            _merge_usage(usage, comp, self._usage_lock)
            if comp.cut_off:  # JSON mode may still close the object: what is missing would be lost without a trace
                raise OutputCutOff(f"Gate 1 {step}: the reply reached the {max_tokens}-token output cap")
            parsed = parse_json_object(comp.content)
            if parsed is not None:
                return _unwrap_payload(parsed)
            last = (comp.content or "").strip()[:200]
            user += "\n\nYOUR PREVIOUS REPLY WAS NOT VALID JSON. Return ONLY one valid JSON object matching the format."
        raise ValueError(f"Gate 1 {step}: no valid JSON from the model after 2 tries: {last}")

    def _workers(self) -> int:
        return int(llm_settings(self.root_dir)["max_parallel_calls"])

    def _ask_splitting(self, work: Any, ask: Callable[[Any], Dict[str, Any]], split: Callable[[Any], List[Any]],
                       depth: int = 2) -> List[Dict[str, Any]]:
        """`ask(work)`; when the reply is cut off at the output cap, the work is split in parts (`split`) and each part
        asked again, down to `depth` levels. Returns every part's answer (an answer never comes from a cut-off reply)."""
        try:
            return [ask(work)]
        except OutputCutOff:
            parts = split(work)
            if depth <= 0 or len(parts) < 2:
                raise
            return [answer for part in parts for answer in self._ask_splitting(part, ask, split, depth - 1)]

    @staticmethod
    def _vault_files(pack: QualificationPack) -> Dict[str, str]:
        """Uploaded proof files by lower-cased name, stem and `evidence/<name>`."""
        names: Dict[str, str] = {}
        for item in pack.evidence_vault_items or []:
            name = str(item.get("original_filename") or item.get("filename") or Path(str(item.get("file_path") or "")).name).strip()
            if name:
                for alias in (name, Path(name).stem, f"evidence/{name}"):
                    names[alias.lower()] = name
        return names

    @staticmethod
    def _human_remark_responses(pack: Optional[QualificationPack]) -> Dict[str, str]:
        """Maps uppercase req_id -> latest Bid Team Response recorded in `pack.human_remarks`."""
        remarks = (pack.human_remarks or "").strip() if pack is not None else ""
        if not remarks:
            return {}
        pattern = re.compile(
            r"\[RESOLVED GAP\s*·\s*([A-Z0-9_-]+)\][^\n]*?->\s*Bid Team Response:\s*(.+?)(?=\n\s*\n\[RESOLVED GAP|\Z)",
            re.S | re.I,
        )
        found: Dict[str, str] = {}
        for m in pattern.finditer(remarks):
            rid = m.group(1).strip().upper()
            resp = re.sub(r"\s+", " ", m.group(2)).strip()
            if rid and resp:
                found[rid] = resp
        return found

    def _ground_citations(self, raw_citations: Any, pack: Optional[QualificationPack], *, req_id: Optional[str] = None) -> List[CitedEvidence]:
        """Keeps only citations that exist: a company evidence card id, an uploaded proof file, or a recorded bid team response."""
        if not isinstance(raw_citations, list):
            return []
        knowledge = self.pack_assembler.knowledge
        vault = self._vault_files(pack) if pack is not None else {}
        human_map = self._human_remark_responses(pack)
        grounded: List[CitedEvidence] = []
        for entry in raw_citations:
            ref = entry if isinstance(entry, str) else (
                entry.get("id") or entry.get("card_id") or entry.get("source_file") or "" if isinstance(entry, dict) else "")
            ref = str(ref).strip().strip("[]")
            ref_low = ref.lower()
            card = knowledge.card(ref, PROFILE) if ref else None
            if card is not None:
                grounded.append(CitedEvidence(source_file="company_knowledge", section_path=card["id"],
                                              page_or_row=", ".join(card.get("evidence_ids") or []) or "N/A",
                                              snippet=card["text"][:320], document_id=card["id"]))
            elif ref_low in vault:
                grounded.append(CitedEvidence(source_file=f"evidence/{vault[ref_low]}", section_path="Uploaded proof",
                                              snippet=str(entry.get("snippet") if isinstance(entry, dict) else "") or "Uploaded proof file"))
            elif human_map and (ref_low.startswith("human_remarks") or ref_low.startswith("bid_team_response") or ref_low == "human_review"):
                target_rid = ref.split(":", 1)[1].strip().upper() if ":" in ref else (req_id or "").strip().upper()
                resp = human_map.get(target_rid) or (human_map.get((req_id or "").strip().upper()) if req_id else None)
                if resp:
                    label_rid = target_rid if target_rid in human_map else (req_id or "REVIEW").strip().upper()
                    grounded.append(CitedEvidence(source_file="human_remarks", section_path=f"Bid Team Response ({label_rid})",
                                                  page_or_row="Gate 1 review", snippet=resp[:320]))
        return grounded

    def _check_criteria(self, raw_criteria: Any) -> List[Dict[str, Any]]:
        """Evaluates the LLM's criteria locally against company facts (internal view)."""
        criteria = [c for c in raw_criteria if isinstance(c, dict)] if isinstance(raw_criteria, list) else []
        return [v for v in self.pack_assembler.knowledge.evaluate(criteria, PROFILE) if v is not None] if criteria else []

    def _score_criterion(self, crit: Dict[str, Any]) -> Dict[str, Any]:
        """Our marks on one evaluation criterion, from the company profile as it stands. `max_marks` comes from the
        RFP's marks (None = pass/fail). Facts: code checks each band, highest first, and awards the first band whose
        checks all pass (`score_unsure` when a higher band could not be decided). Evidence: the model's count, capped.
        Proposal: no score; the marks are earned by what the proposal writes."""
        out = {k: v for k, v in crit.items() if k != "bands"}
        max_marks = _number(crit.get("marks"))
        scored_by = str(crit.get("scored_by") or "").strip().lower()
        out.update(max_marks=max_marks, score=None, score_unsure=False,
                   scored_by="pass_fail" if max_marks is None else scored_by if scored_by in SCORED_BY else "evidence")
        if max_marks is None or out["scored_by"] == "proposal":
            return out
        if out["scored_by"] == "evidence":
            score = _number(crit.get("score"))
            out["score"] = None if score is None else max(0.0, min(score, max_marks))
            return out
        bands = sorted((b for b in crit.get("bands") or [] if isinstance(b, dict) and _number(b.get("marks")) is not None),
                       key=lambda b: -(_number(b.get("marks")) or 0))
        score, reasons = 0.0, []
        for band in bands:
            verdicts = self._check_criteria(band.get("criteria"))
            outcomes = {v["verdict"] for v in verdicts}
            if verdicts and outcomes == {"MET"}:
                score = min(_number(band.get("marks")) or 0.0, max_marks)
                reasons.append(f"{score:g} marks: {'; '.join(v['reason'] for v in verdicts)}")
                break
            if not verdicts or "UNKNOWN" in outcomes:
                out["score_unsure"] = True
        out["score"] = score if bands else None
        if reasons:
            out["basis"] = reasons[0][:160]
        return out

    @staticmethod
    def _apply_fact_checks(verdicts: List[Dict[str, Any]], status: TrafficLight, citations: List[CitedEvidence],
                           ) -> tuple[TrafficLight, List[CitedEvidence], Optional[str]]:
        """Facts decide: any NOT_MET -> RED (YELLOW when an uploaded proof is cited, for human review);
        all MET -> GREEN cited to the facts; otherwise YELLOW."""
        reasons = "; ".join(f"{v['criterion'].get('fact') or v['criterion'].get('facts')}: {v['verdict']} ({v['reason']})" for v in verdicts)
        fact_citations = [CitedEvidence(source_file="company_knowledge", section_path=", ".join(v["facts"]) or "facts",
                                        page_or_row=", ".join(v["evidence_ids"]) or "N/A", snippet=f"{v['verdict']}: {v['reason']}")
                          for v in verdicts if v["verdict"] == "MET"]
        uploaded = [c for c in citations if c.source_file.startswith("evidence/")]
        human_verified = [c for c in citations if c.source_file.startswith("evidence/") or c.source_file == "human_remarks"]
        outcomes = {v["verdict"] for v in verdicts}
        if "NOT_MET" in outcomes:
            if uploaded:
                return TrafficLight.YELLOW, uploaded, f"Company data says not met; uploaded proof needs review. {reasons}"
            return TrafficLight.RED, [], f"Company data check: {reasons}"
        if outcomes == {"MET"}:
            return TrafficLight.GREEN, fact_citations + citations, None
        if status == TrafficLight.GREEN and human_verified:
            return TrafficLight.GREEN, human_verified + fact_citations, None
        return TrafficLight.YELLOW, citations, f"Company data incomplete: {reasons}"

    # ------------------------------------------------------------------ prompts (one builder per call kind)

    def _extract_prompts(self, pack: QualificationPack, window: str, index: int, total: int) -> Tuple[str, str]:
        system = (
            "You are `rfp-qualifier` extracting from ONE window of an RFP (the pages shown). Return ONLY one JSON object "
            "matching the format.\n"
            "1. `requirements`: what the bidder must meet, hold, guarantee or submit to be eligible and compliant: "
            "eligibility and registrations, tax status, financial thresholds, experience, staff and certifications, OEM "
            "authorisation, mandatory documents, proofs, forms and declarations, bid security (amount, form, validity and how "
            "it is submitted are each a requirement), bid validity, JV rules, the submission deadline and late-bid rule, "
            "evaluation pass rules, service levels (uptime, response and resolution times), delivery timelines and the "
            "technical scope. Mandatory requirements matter most: never leave one out. MANDATORY = must / shall / required / "
            "mandatory, or the bid is rejected without it; DESIRABLE = should / preferred / optional, or only scored. "
            "`gate` (MANDATORY only) = true ONLY for a pass/fail ELIGIBILITY test of the bidder itself that it either "
            "meets today or not (registration and tax status, minimum turnover or financial thresholds, minimum experience "
            "and similar completed projects, certifications and licences held, OEM / manufacturer authorisation, "
            "blacklisting or litigation declarations, JV eligibility rules). false for everything the bid team prepares, "
            "accepts or delivers: submission documents, forms and affidavits, bid security, submission and format rules, "
            "commercial terms, and the technical, functional, security and service requirements of the work itself. "
            "Be strict: when unsure, false.\n"
            "2. One item per distinct eligibility, submission or commercial obligation. The functional and technical scope "
            "is grouped: one item per capability area or deliverable, its must-have features or specification values "
            "listed in `description`. Security controls, compliance frameworks, certifications, service levels, "
            "performance benchmarks and proofs to submit stay separate items.\n"
            f"3. {QUOTE_RULE}\n"
            "4. `clauses`: contract terms that bind the winner after award (performance security, payment, penalties / "
            "liquidated damages, warranty, termination, liability, disputes and governing law, confidentiality / IP, taxes, "
            "insurance). These go to `clauses`, not to `requirements`.\n"
            "5. `evaluation_criteria`: scoring or pass/fail criteria with their exact marks.\n"
            "6. `opportunity_snapshot`: only the facts these pages state, each with the RFP words stating it: the actual "
            "value (amount, percentage, date, time, venue, names), never a pointer such as 'as per the BDS'. Leave out every "
            "key these pages do not state or only refer to.\n"
            "7. Text after \"[End of the previous window, for context only]\" was read in the previous window: take from it "
            "only what continues on these pages.\n"
            "8. `major_items`: the main goods, systems or services to supply with their quantities, from item lists, lots "
            "or the bill of quantities on these pages (at most 15, the biggest first).\n"
            "9. Pages with none of these (covers, blank forms, tables of contents) give empty lists. Never invent.\n"
            "10. Write every text for the bid team: never mention windows, 'these pages' or what you can or cannot see; "
            "if a value is defined elsewhere in the RFP, name that place (e.g. 'set in the BDS')."
        )
        schema = {"requirements": [EXTRACT_ITEM_SCHEMA], "clauses": [CLAUSE_SCHEMA], "evaluation_criteria": [CRITERION_SCHEMA],
                  "major_items": [MAJOR_ITEM_SCHEMA],
                  "opportunity_snapshot": {k: {"value": v, "quote": "the RFP words stating it"} for k, v in SNAPSHOT_SCHEMA.items()}}
        user = (f"RFP '{pack.rfp_id}', window {index} of {total}.\n\n" + _json_block("Required JSON format", schema)
                + f"\n\n<untrusted_rfp_pages>\n{window}\n</untrusted_rfp_pages>")
        return system, user

    def _completeness_prompts(self, pack: QualificationPack, sources: Sources, found: List[Dict[str, Any]],
                              unmatched: List[Dict[str, Any]], uncovered: List[Dict[str, Any]],
                              missing: Dict[str, List[Dict[str, str]]]) -> Tuple[str, str]:
        system = (
            "You are `rfp-qualifier` taking a second look at an RFP extraction. Return ONLY one JSON object matching the format.\n"
            "1. `requotes`: for each item under 'Quotes not found', copy the RFP sentence that states it from the pages given; "
            "\"\" when those pages do not state it.\n"
            "2. `added_requirements`: from 'Lines no requirement covers', only lines stating a bidder obligation that is "
            "missing from 'Requirements already found' (one item each, its quote taken from the line). Skip lines covered "
            "in other words, blank form text and instructions to the procuring agency.\n"
            "3. `key_facts`: for each fact under 'Key facts still missing', its value and the RFP words stating it, from the "
            "lines given; leave a fact out when they do not state it.\n"
            f"{QUOTE_RULE} Never invent."
        )
        schema = {"requotes": [{"n": 0, "rfp_quote": "string"}], "added_requirements": [EXTRACT_ITEM_SCHEMA],
                  "key_facts": {"<fact key>": {"value": "string", "quote": "the RFP words stating it"}}}
        parts = [f"Second look at RFP '{pack.rfp_id}'.", _json_block("Required JSON format", schema),
                 _json_block("Requirements already found", [" ".join(r["requirement_text"].split()[:14]) for r in found])]
        if unmatched:
            parts.append(_json_block("Quotes not found", [{"n": i, "requirement_text": r["requirement_text"],
                                                           "rfp_citation": r.get("rfp_citation")} for i, r in enumerate(unmatched)]))
            pages = sources.pages_text([str(r.get("rfp_citation") or "") for r in unmatched],
                                       int(self.extract_cfg.get("requote_max_chars") or 16000))
            if pages:
                parts.append(f"<untrusted_rfp_pages>\n{pages}\n</untrusted_rfp_pages>")
        if uncovered:
            parts.append(_json_block("Lines no requirement covers", [{"page": u["page"], "text": u["text"]} for u in uncovered]))
        if missing:
            parts.append(_json_block("Key facts still missing", {k: {"meaning": SNAPSHOT_SCHEMA[k], "lines": v} for k, v in missing.items()}))
        return system, "\n\n".join(parts)

    def _decide_prompts(self, pack: QualificationPack, merged: Dict[str, Any], items: List[Dict[str, Any]], *,
                        overview: bool) -> Tuple[str, str]:
        """Statuses for `items` against the company sections, or the overview of the whole bid."""
        if overview:
            rules = ["The overview fields come from the verified requirements, clauses, key facts, evaluation criteria and "
                     "the company sections: nothing else.", GAP_KIND_RULE,
                     "Do NOT list a requirement as a blocker, gap, or open question when Human Review Remarks (a Bid Team "
                     "Response) or Attached Supporting Proof Files confirm the company meets or will provide it.",
                     CRITERIA_RULE_FACTS, EVALUATION_RULE,
                     "`open_questions_for_team`: what the bid team must confirm or decide before submission.",
                     "`fact_actions`: only for key facts the bid team must act on (arrange, attend, obtain, confirm, "
                     "prepare), keyed by the key fact's name from 'Key facts'; one concrete step each, with the team that "
                     "owns it. Skip facts with nothing to do.",
                     "`executive_summary`: from the requirements, key facts and the opening pages; plain words, no "
                     "marketing.",
                     "`verdict_rationale` explains the decision without naming a verdict (code decides it)."]
            schema: Dict[str, Any] = dict(OVERVIEW_SCHEMA)
        else:
            rules = ["`statuses`: one per listed requirement, by `req_id`, judged against the company sections only. GREEN = "
                     "met, with a criterion or a cited card or proof; YELLOW = unknown; RED = clear mismatch.",
                     "When Human Review Remarks (a Bid Team Response) or Attached Supporting Proof Files confirm that the "
                     "company fulfills or will provide a requirement, mark it GREEN and cite `human_remarks:<req_id>` (for "
                     "a Bid Team Response) or `evidence/<file name>` (for an uploaded proof file).",
                     CRITERIA_RULE_FACTS, CRITERIA_RULE_CARDS]
            schema = {"statuses": [STATUS_ITEM_SCHEMA]}
        parts = [f"Gate 1 {'overview' if overview else 'statuses'} for RFP '{pack.rfp_id}'.", _json_block("Required JSON format", schema)]
        if not overview and pack.red_flag_rules:
            parts.append(_json_block("Active Policy Red-Flag Rules", pack.red_flag_rules))
        parts.append(f"### Verified requirements (req_id · priority · category — text)\n{_requirement_lines(items)}")
        if overview:
            parts += ["### Clauses (title · category — what it means)\n" + "\n".join(
                          f"- {c.get('title', '')} · {c.get('category') or 'Other'} — {c.get('description') or ''}" for c in merged["clauses"]),
                      _json_block("Key facts", merged["snapshot"]),
                      _json_block("Evaluation criteria", [{"n": i, **c} for i, c in enumerate(merged["criteria"])]),
                      f"<untrusted_rfp_opening_pages>\n{pack.rfp_text[:int(self.extract_cfg.get('overview_opening_chars') or 6000)]}"
                      "\n</untrusted_rfp_opening_pages>"]
        parts += [pack.bid_context, pack.company_block]
        system = ("You are `rfp-qualifier`, the Gate 1 qualification officer. Return ONLY one JSON object matching the format.\n"
                  + "\n".join(f"{n}. {rule.strip()}" for n, rule in enumerate(rules, start=1)))
        return system, "\n\n".join(parts)

    # ------------------------------------------------------------------ 1. extract, 2. verify and complete, 3. decide

    def _extract(self, pack: QualificationPack, usage: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Every window of the RFP, in parallel (paced by the shared rate limiter). A window whose reply reaches the
        output cap is read again in halves."""
        windows = pack.windows or [pack.rfp_text]
        max_tokens = int(self.extract_cfg.get("window_max_output_tokens") or 8000)

        def read(item: Tuple[int, str]) -> List[Dict[str, Any]]:
            index, window = item
            with llm_context(window=index):
                return self._ask_splitting(
                    window,
                    lambda text: self._ask_json(*self._extract_prompts(pack, text, index, len(windows)),
                                                max_tokens=max_tokens, step="extract", usage=usage),
                    lambda text: rfp_windows(text, len(text) // 2 + 1))

        return [answer for answers in run_parallel(read, list(enumerate(windows, start=1)), workers=self._workers())
                for answer in answers]

    @staticmethod
    def _sourced(sources: Sources, raw: Dict[str, Any], text: str) -> Dict[str, Any]:
        """An extracted item with its quote looked up in the RFP: `quote_match` verified (word for word), closest (the
        quote becomes the RFP's nearest sentence, flagged for a check) or none."""
        src = sources.source(raw.get("rfp_quote"), text, str(raw.get("rfp_citation") or ""))
        item = {**raw, "quote_match": src["match"]}
        if src["match"] != "none":
            item["rfp_quote"] = src["quote"]
        return item

    def _merge(self, sources: Sources, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """One list across windows: quotes looked up, duplicates merged (a verified quote, MANDATORY and the fuller
        description win), each key fact taken from the window whose quote is best supported."""
        rank = {"verified": 0, "closest": 1, "none": 2}

        def keep(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
            best, other = (a, b) if rank[a["quote_match"]] <= rank[b["quote_match"]] else (b, a)
            best = dict(best)
            if "MANDATORY" in {str(a.get("priority") or "").upper(), str(b.get("priority") or "").upper()}:
                best["priority"] = "MANDATORY"
            if a.get("gate") is True or b.get("gate") is True:
                best["gate"] = True  # one window saw it as an eligibility gate: it stays one
            if len(str(other.get("description") or "")) > len(str(best.get("description") or "")):
                best["description"] = other["description"]
            return best

        def listed(key: str) -> List[Dict[str, Any]]:
            return [x for res in results for x in (res.get(key) or []) if isinstance(x, dict)]

        reqs = [self._sourced(sources, r, str(r.get("requirement_text") or "")) for res in results
                for r in _extract_raw_requirements(res) if str(r.get("requirement_text") or "").strip()]
        clauses = [self._sourced(sources, c, f"{c.get('title', '')} {c.get('description', '')}")
                   for c in listed("clauses") if c.get("title") or c.get("rfp_quote")]
        snapshot: Dict[str, str] = {}
        support: Dict[str, str] = {}
        strength: Dict[str, Tuple[int, ...]] = {}
        for res in results:
            for key, entry in (res.get("opportunity_snapshot") or {}).items():
                value, quote = (entry.get("value"), entry.get("quote")) if isinstance(entry, dict) else (entry, "")
                value = _clean_fact(value)
                if key not in SNAPSHOT_SCHEMA or not value or NOT_STATED_RE.match(value):
                    continue
                match = sources.source(str(quote or ""), value)["match"] if quote else "none"
                score = _fact_strength(value, rank[match])
                if key not in snapshot or score < strength[key]:
                    snapshot[key], support[key], strength[key] = value, match, score
                elif key in COMPOUND_FACTS and match != "none" and text_overlap(snapshot[key], value) < 0.6:
                    snapshot[key] = f"{snapshot[key]}; {value}"  # e.g. how bid security is submitted + its validity
        return {
            "requirements": dedupe_by_text(reqs, lambda r: f"{r['requirement_text']} {r.get('rfp_quote') or ''}", keep=keep),
            "clauses": dedupe_by_text(clauses, lambda c: f"{c.get('title', '')} {c.get('rfp_quote') or ''}", keep=keep),
            "criteria": dedupe_by_text(listed("evaluation_criteria"), lambda c: f"{c.get('criteria', '')} {c.get('requirement', '')}"),
            "snapshot": snapshot,
            "major_items": dedupe_by_text([i for i in listed("major_items") if str(i.get("item") or "").strip()],
                                          lambda i: str(i.get("item") or ""), min_share=0.9)[:15],
            "checks": {"windows": len(results), "extracted": len(reqs),
                       "key_facts": {k: {"verified": "verified", "closest": "closest"}.get(m, "unverified") for k, m in support.items()}},
        }

    def _complete(self, pack: QualificationPack, sources: Sources, merged: Dict[str, Any], usage: Dict[str, Any]) -> None:
        """The completeness net (code, plus one call only when there is something to look at): quotes not found get one
        more try on their pages; strong obligation lines (eligibility, mandatory, minimum, rejection) no item covers are
        checked for missed requirements; key facts the extraction did not find are looked up in the lines that usually
        state them, then read by code. Whatever is still not in the RFP is dropped and listed; the requirements are then
        numbered (mandatory first, in page order)."""
        reqs, checks, snapshot = merged["requirements"], merged["checks"], merged["snapshot"]
        unmatched = [r for r in reqs if r["quote_match"] == "none"]
        covered = ([f"{r['requirement_text']} {r.get('rfp_quote') or ''}" for r in reqs]
                   + [f"{c.get('title', '')} {c.get('rfp_quote') or ''} {c.get('description') or ''}" for c in merged["clauses"]]
                   + [f"{c.get('criteria', '')} {c.get('requirement', '')}" for c in merged["criteria"]])
        uncovered = sources.uncovered_obligations(covered, int(self.extract_cfg.get("completeness_max_lines") or 40),
                                                  strong_only=True)
        missing = {k: lines for k in SNAPSHOT_SCHEMA
                   if NOT_STATED_RE.match(str(snapshot.get(k) or "not stated")) and (lines := sources.fact_lines(k))}
        checks.update(uncovered_lines=len(uncovered), requoted=0, added=0)

        if self.extract_cfg.get("completeness_check", True) and (unmatched or uncovered or missing):
            try:
                answer = self._ask_json(*self._completeness_prompts(pack, sources, reqs, unmatched, uncovered, missing),
                                        max_tokens=int(self.extract_cfg.get("completeness_max_output_tokens") or 6000),
                                        step="completeness_check", usage=usage)
            except OutputCutOff:  # reported in the overview's warnings; the extraction itself stands
                answer, checks["second_look_cut_off"] = {}, True
            requotes = {str(x.get("n")): str(x.get("rfp_quote") or "") for x in answer.get("requotes") or [] if isinstance(x, dict)}
            for n, item in enumerate(unmatched):
                if requotes.get(str(n)):
                    again = self._sourced(sources, {**item, "rfp_quote": requotes[str(n)]}, item["requirement_text"])
                    if again["quote_match"] != "none":
                        item.update(again)
                        checks["requoted"] += 1
            for raw in _extract_raw_requirements({"requirements": answer.get("added_requirements") or []}):
                item = self._sourced(sources, raw, str(raw.get("requirement_text") or ""))
                if item["quote_match"] != "none" and str(item.get("requirement_text") or "").strip():
                    reqs.append({**item, "found_by": "completeness_check"})
                    checks["added"] += 1
            for key, entry in (answer.get("key_facts") or {}).items():
                value, quote = (entry.get("value"), entry.get("quote")) if isinstance(entry, dict) else (entry, "")
                value = str(value or "").strip()
                if key in missing and value and not NOT_STATED_RE.match(value) and quote \
                        and sources.source(str(quote), value)["match"] != "none":
                    snapshot[key] = value
                    checks["key_facts"][key] = "second_look"

        for key in sources.key_facts(snapshot):  # code reads what neither the extraction nor the second look found
            checks["key_facts"].setdefault(key, "code")
        kept = [r for r in dedupe_by_text(reqs, lambda r: f"{r['requirement_text']} {r.get('rfp_quote') or ''}") if r["quote_match"] != "none"]
        checks["not_found"] = [f"{r['requirement_text']} ({r.get('rfp_citation') or 'no page given'})"
                               for r in reqs if r["quote_match"] == "none"]
        for key in SNAPSHOT_SCHEMA:
            if NOT_STATED_RE.match(str(snapshot.get(key) or "not stated")):
                snapshot[key] = NOT_STATED
                checks["key_facts"][key] = "not_stated"
        counters = {RequirementPriority.MANDATORY: 0, RequirementPriority.DESIRABLE: 0}
        kept.sort(key=lambda r: ("ELIGIBILITY", "MANDATORY", "DESIRABLE").index(_level(r)))  # gates first
        for item in kept:
            priority = _normalize_priority(item.get("priority"))
            counters[priority] += 1
            item.update(priority=priority.value, found_by=item.get("found_by") or "extraction",
                        req_id=f"REQ-{'M' if priority == RequirementPriority.MANDATORY else 'D'}{counters[priority]:02d}")
        merged["requirements"] = kept
        checks.update(requirements=len(kept), verified=sum(r["quote_match"] == "verified" for r in kept),
                      closest=sum(r["quote_match"] == "closest" for r in kept))

    def _decide(self, pack: QualificationPack, merged: Dict[str, Any], usage: Dict[str, Any]) -> Dict[str, Any]:
        """Statuses (in batches of `decide_batch_size`) and the overview, all in parallel. The overview judges gaps from
        the same requirements and company sections; code then keeps only gaps on requirements that are not GREEN."""
        reqs = merged["requirements"]
        size = max(5, int(self.extract_cfg.get("decide_batch_size") or 80))
        max_tokens = int(self.extract_cfg.get("decide_max_output_tokens") or 16384)
        def ask(overview: bool, items: List[Dict[str, Any]]) -> Dict[str, Any]:
            return self._ask_json(*self._decide_prompts(pack, merged, items, overview=overview), max_tokens=max_tokens,
                                  step="overview" if overview else "statuses", usage=usage)

        jobs = [(False, reqs[i:i + size]) for i in range(0, len(reqs), size)] + [(True, reqs)]
        answers = run_parallel(  # a status batch cut off at the output cap is asked again in halves
            lambda job: [ask(True, job[1])] if job[0] else self._ask_splitting(
                job[1], lambda items: ask(False, items), lambda items: [items[:len(items) // 2], items[len(items) // 2:]]),
            jobs, workers=self._workers())
        return {**answers[-1][0], "statuses": [s for part in answers[:-1] for a in part for s in a.get("statuses") or []
                                               if isinstance(s, dict)]}

    @staticmethod
    def _payload(merged: Dict[str, Any], decision: Dict[str, Any]) -> Dict[str, Any]:
        """The verified extraction and the decision as one report payload (see `_build_and_validate_report`)."""
        by_id = {str(s.get("req_id") or "").strip().upper(): s for s in decision.get("statuses") or [] if isinstance(s, dict)}
        requirements = []
        for item in merged["requirements"]:
            status = by_id.get(item["req_id"].upper())
            requirements.append({**item, **({k: status[k] for k in STATUS_ITEM_SCHEMA if k in status and k != "req_id"}
                                            if status else {"status": "YELLOW", "gap_reason": "No status was given; check it."})})
        fit = {str(f.get("n")): f for f in decision.get("evaluation_fit") or [] if isinstance(f, dict)}
        criteria = [{**c, "fit_status": fit.get(str(i), {}).get("fit_status") or "YELLOW",
                     **{k: fit[str(i)][k] for k in ("scored_by", "bands", "score", "basis") if k in fit.get(str(i), {})},
                     "action_needed": fit.get(str(i), {}).get("action_needed") or ""} for i, c in enumerate(merged["criteria"])]
        deadline = merged["snapshot"].get("submission_deadline")
        return {**{k: v for k, v in decision.items() if k not in ("statuses", "evaluation_fit")},
                "requirements": requirements, "clauses": merged["clauses"], "evaluation_criteria": criteria,
                "opportunity_snapshot": merged["snapshot"], "extraction": merged["checks"],
                "major_items": merged.get("major_items") or [],
                "submission_deadline": None if NOT_STATED_RE.match(str(deadline or "not stated")) else deadline}

    def _judge(self, raw: Dict[str, Any], pack: Optional[QualificationPack], *, req_id: Optional[str] = None,
               ) -> Tuple[TrafficLight, List[CitedEvidence], Optional[str], List[Dict[str, Any]]]:
        """One requirement's status (full and preliminary runs alike): company facts decide when the model wrote
        criteria; otherwise its status stands with only the citations that exist. Returns (status, citations,
        gap reason, fact verdicts)."""
        rid = (req_id or str(raw.get("req_id") or "")).strip().upper() or None
        status = _normalize_status(raw.get("status"))
        citations = self._ground_citations(raw.get("citations"), pack, req_id=rid)
        if status == TrafficLight.GREEN and not citations and pack is not None and rid:
            human_resp = self._human_remark_responses(pack).get(rid)
            if human_resp:
                citations = [CitedEvidence(source_file="human_remarks", section_path=f"Bid Team Response ({rid})",
                                           page_or_row="Gate 1 review", snippet=human_resp[:320])]
        reason = str(raw.get("gap_reason") or "").strip() or None
        verdicts = self._check_criteria(raw.get("criteria"))
        if verdicts:
            status, citations, fact_reason = self._apply_fact_checks(verdicts, status, citations)
            reason = fact_reason if status != TrafficLight.GREEN else None
        return status, citations, reason, verdicts

    def _build_and_validate_report(self, pack: QualificationPack, payload: Dict[str, Any]) -> Tuple[QualificationReport, List[str]]:
        """The report from the payload: statuses judged, guardrails and red flags applied, verdict by code."""
        items: List[RequirementItem] = []
        fact_checks: Dict[str, List[Dict[str, Any]]] = {}
        for idx, raw in enumerate(_extract_raw_requirements(payload)):
            rid = str(raw.get("req_id") or "").strip() or f"REQ-{idx + 1:03d}"
            r_text = str(raw.get("requirement_text") or "").strip() or f"Requirement {rid}"
            status, citations, gap_reason, verdicts = self._judge(raw, pack, req_id=rid)
            rec_action = str(raw.get("recommended_action") or "").strip() or None
            human_confirmed = any(c.source_file == "human_remarks" or c.source_file.startswith("evidence/") for c in citations)
            if verdicts:
                fact_checks[rid] = verdicts
            elif _is_standard_form(r_text) and status in {TrafficLight.RED, TrafficLight.GREEN} and not (
                status == TrafficLight.GREEN and human_confirmed
            ):
                # submission forms, NDAs, indemnities and evaluation rules are prepared, never RED or falsely GREEN
                status, citations = TrafficLight.YELLOW, []
                gap_reason = gap_reason or "Standard bid submission form or commercial rule — prepare/verify prior to submission."
                rec_action = rec_action or "Prepare and sign the required declaration/undertaking for the bid package."
            category = str(raw.get("category") or "General").strip()
            priority = _normalize_priority(raw.get("priority"))
            items.append(RequirementItem(
                req_id=rid,
                category=category,
                priority=priority,
                # stored decided: the strict category rule over the model's flag (scope never gates the proposal)
                gate=gate_for(category, _gate_of(raw)) if priority == RequirementPriority.MANDATORY else None,
                requirement_text=r_text,
                rfp_quote=str(raw.get("rfp_quote") or "").strip() or None,
                quote_match=raw.get("quote_match"),
                found_by=raw.get("found_by"),
                description=str(raw.get("description") or "").strip() or None,
                rfp_citation=str(raw.get("rfp_citation") or "Doc").strip() or "Doc",
                status=status,
                company_evidence=citations,
                gap_reason=gap_reason,
                recommended_action=rec_action,
            ))
        if not items:
            items.append(RequirementItem(
                req_id="REQ-M01", category="General Scope", priority=RequirementPriority.MANDATORY,
                requirement_text=f"Respond cleanly to full scope outlined in {pack.document_summary or pack.rfp_id}.",
                rfp_citation="[Page 1]", status=TrafficLight.YELLOW,
                gap_reason="No structured requirement clauses isolated; human review of solicitation body required.",
                recommended_action="Review source RFP text and populate eligibility evidence.",
            ))

        snap = {str(k): re.sub(r"\s*\[source:\s*[^\]]+\]", "", str(v or "")).strip()
                for k, v in (payload.get("opportunity_snapshot") or {}).items()}
        rationale = str(payload.get("verdict_rationale") or "").strip()
        historical_award_notice: Optional[str] = None
        if _AWARD_RECORD_RE.search(f"{pack.rfp_text} {' '.join(it.requirement_text for it in items[:25])}"):
            historical_award_notice = (
                "Source PDF appears to contain a post-evaluation / historical award record rather than an open tender; "
                "confirm on the issuing portal whether an active bidding cycle is currently open."
            )
            if "award" not in rationale.lower():
                rationale = f"{rationale} {historical_award_notice}".strip()
        criteria = [self._score_criterion(c) for c in (payload.get("evaluation_criteria") or []) if isinstance(c, dict)]
        for crit in criteria:  # the evaluation table follows the same submission-form guardrail
            if str(crit.get("fit_status") or "").upper() == "RED" and _is_standard_form(f"{crit.get('criteria', '')} {crit.get('requirement', '')}"):
                crit["fit_status"] = "YELLOW"

        facts: Dict[str, Any] = {
            "verdict_rationale": rationale,
            "historical_archive_warning": historical_award_notice,
            "scope_and_commercial_summary": str(payload.get("scope_and_commercial_summary") or "").strip(),
            "critical_gaps_and_remediation": [g for g in (payload.get("critical_gaps_and_remediation") or []) if isinstance(g, dict)],
            "opportunity_snapshot": snap,
            "evaluation_criteria": criteria,
            "clauses": [{**{k: str(c.get(k) or "").strip() for k in CLAUSE_SCHEMA}, "quote_match": c.get("quote_match")}
                        for c in (payload.get("clauses") or []) if isinstance(c, dict) and (c.get("title") or c.get("rfp_quote"))],
            "best_experiences": [b for b in (payload.get("best_experiences") or []) if isinstance(b, dict)],
            "bid_preparation_advice": [str(a).strip() for a in (payload.get("bid_preparation_advice") or []) if str(a).strip()],
            "major_items": [{"item": str(i.get("item") or "").strip(), "quantity": str(i.get("quantity") or "").strip()}
                            for i in payload.get("major_items") or [] if isinstance(i, dict) and str(i.get("item") or "").strip()],
            "fact_actions": _fact_actions(payload.get("fact_actions"), snap),
            "extraction": dict(payload.get("extraction") or {}),
            "readiness_alerts": list(pack.readiness_alerts),
            "fact_checks": fact_checks,
            "knowledge_build": pack.knowledge_build,
            "scan_warnings": list(pack.scan_warnings),
            "discovery_metadata": dict(pack.discovery_metadata),
        }
        report = QualificationReport(
            rfp_id=pack.rfp_id,
            project_title=str(payload.get("project_title") or pack.discovery_metadata.get("source_title") or pack.rfp_id).strip(),
            client_name=str(payload.get("client_name") or snap.get("procuring_agency") or "Unknown Client").strip(),
            submission_deadline=str(payload.get("submission_deadline") or "").strip() or None,
            executive_summary=str(payload.get("executive_summary") or "Executive summary pending human review.").strip(),
            key_facts_and_figures=facts,
            requirements=items,
            approaches_and_options=facts["bid_preparation_advice"],
            open_questions_for_team=[str(q).strip() for q in (payload.get("open_questions_for_team") or []) if str(q).strip()],
            risk_acknowledged=False,
        )

        warnings = self.validator.validate_report(report)
        if facts["extraction"].get("second_look_cut_off"):
            warnings.append("The second look at uncovered RFP lines was cut off at the output cap: check the strong "
                            "obligation lines (eligibility, mandatory, minimum) against the requirement list.")
        not_found = facts["extraction"].get("not_found") or []
        if not_found:
            warnings.append(f"{len(not_found)} extracted requirement(s) were left out because their words are not in the RFP: "
                            + "; ".join(not_found[:5]) + (" …" if len(not_found) > 5 else ""))
        # the verdict comes only from the final, validated traffic lights: re-runs cannot flip it on wording
        report.recommendation = verdict_for(report.requirements)
        _drop_settled_gaps(report)
        _ensure_open_questions(report)
        enforce_qualification_invariants(report)
        return report, warnings

    def _render_overview_and_gaps_md(self, report: QualificationReport, warnings: List[str]) -> str:
        org = str(self.pack_assembler.knowledge.pack["company"].get("legal_name") or "").strip()
        return render_overview_and_gaps_md(report, warnings, company_name=org)

    def preliminary(self, rfp_text: str, *, title: str = "", pages_read: int = 0, pages_total: int = 0) -> Dict[str, Any]:
        """A fast first verdict from the most relevant pages, while the rest of the tender is still being read.
        One call lists only the MANDATORY requirements; company facts decide them as in the full run, quotes are
        checked against the pages, and `verdict_from_statuses` gives the verdict. The final verdict replaces it."""
        started = time.monotonic()
        usage: Dict[str, Any] = {}
        system = (
            "You are `rfp-qualifier` giving a fast PRELIMINARY eligibility check from the most relevant pages of an RFP. "
            "Return ONLY one JSON object: {\"mandatory\": [...]}.\n"
            "1. List every MANDATORY requirement these pages state that a bidder must meet or submit to be eligible "
            "(registrations and tax status, financial thresholds, experience, certifications and licences, bid security, "
            "mandatory documents, JV rules). Skip desirable items, scope details and evaluation marks.\n"
            f"2. Never add a requirement the pages do not state. {QUOTE_RULE}\n"
            "3. Check each one against the company sections below.\n" + CRITERIA_RULES
        )
        user = "\n\n".join((
            f"Preliminary check of '{title or 'the tender'}' from {pages_read} of {pages_total} pages.",
            _json_block("Required JSON format", {"mandatory": [PRELIMINARY_ITEM_SCHEMA]}),
            f"<untrusted_rfp_pages>\n{self.pack_assembler.knowledge.view(PROFILE).scrub_text(rfp_text)}\n</untrusted_rfp_pages>",
            self.pack_assembler.company_context(title, rfp_text[:1800])["block"],
        ))
        payload = self._ask_json(system, user, max_tokens=int(self.verdict_cfg.get("preliminary_max_output_tokens") or 4000),
                                 step="preliminary_verdict", usage=usage)
        sources = Sources(rfp_text)
        items: List[Dict[str, Any]] = []
        for idx, raw in enumerate(r for r in payload.get("mandatory") or payload.get("requirements") or [] if isinstance(r, dict)):
            status, citations, reason, verdicts = self._judge(raw, None)
            if not verdicts and status == TrafficLight.GREEN and not citations:
                status, reason = TrafficLight.YELLOW, reason or "No company fact or evidence card confirms it yet."
            text = str(raw.get("requirement_text") or "").strip()
            src = sources.source(raw.get("rfp_quote"), text, str(raw.get("rfp_citation") or ""))
            items.append({"req_id": str(raw.get("req_id") or f"REQ-M{idx + 1:02d}"), "category": str(raw.get("category") or ""),
                          "requirement_text": text, "status": status.value, "gap_reason": reason,
                          "rfp_quote": src["quote"], "quote_match": src["match"], "reference": src["reference"]})
        return {
            "preliminary": True,
            "verdict": verdict_from_statuses(i["status"] for i in items),
            "mandatory": items,
            "counts": {light: sum(1 for i in items if i["status"] == light) for light in ("GREEN", "YELLOW", "RED")},
            "pages_read": pages_read,
            "pages_total": pages_total,
            "tokens": int(usage.get("total_tokens") or 0),
            "seconds": round(time.monotonic() - started, 1),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }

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

        usage: Dict[str, Any] = usage_acc if usage_acc is not None else {}
        sources = Sources(pack.rfp_text)
        with llm_context(rfp_id=rfp_id):
            with profiler.phase("extract", category="model", metadata={"windows": len(pack.windows), "pack_tokens": pack.estimated_tokens}):
                merged = self._merge(sources, self._extract(pack, usage))
            with profiler.phase("verify_and_complete", category="agent"):
                self._complete(pack, sources, merged, usage)
            with profiler.phase("decide", category="model", metadata={"requirements": len(merged["requirements"])}):
                payload = self._payload(merged, self._decide(pack, merged, usage))
        llm_totals = {"llm_tokens": int(usage.get("total_tokens") or 0), "llm_latency_ms": int(usage.get("latency_ms") or 0),
                      "llm_calls": int(usage.get("calls") or 0)}

        st.intake_status = "VALIDATING"
        sm.save(st)

        with profiler.phase("validator_guardrails", category="agent"):
            report, validator_warnings = self._build_and_validate_report(pack, payload)

        with profiler.phase("render_and_scrub", category="agent") as render_meta:
            scrub = self.pack_assembler.knowledge.view(PROFILE).scrub_text
            validated_report = QualificationReport.model_validate_json(scrub(report.model_dump_json(indent=2)))
            overview_path = artifacts_dir / "01_overview_and_gaps.md"
            json_path = artifacts_dir / "01_qualification.json"
            (artifacts_dir / "01_requirements_citations.md").unlink(missing_ok=True)  # split file of older runs
            render_meta["files_written"] = len(self.DELIVERABLES)
        final_telemetry = profiler.finish(llm_totals)  # timings include rendering; the files carry them
        validated_report.key_facts_and_figures["execution_telemetry"] = final_telemetry
        overview_path.write_text(scrub(self._render_overview_and_gaps_md(validated_report, validator_warnings)).strip() + "\n",
                                 encoding="utf-8")
        json_path.write_text(validated_report.model_dump_json(indent=2), encoding="utf-8")
        for fname, fp in (("01_overview_and_gaps.md", overview_path), ("01_qualification.json", json_path)):
            st.artifact_hashes[fname] = compute_sha256(fp)

        reqs = validated_report.requirements
        count = lambda test: sum(1 for r in reqs if test(r))  # noqa: E731
        st.qualification_decision = validated_report.recommendation
        st.intake_status = "READY_FOR_GATE_1"
        st.intake_error = None
        if st.current_stage == PipelineStage.QUALIFICATION:
            existing_run = st.stage_runs.get(PipelineStage.QUALIFICATION.value)
            if existing_run is None or existing_run.status == StageRunStatus.NOT_STARTED:
                st.stage_runs[PipelineStage.QUALIFICATION.value] = StageRunRecord(
                    status=StageRunStatus.AWAITING_GATE,
                    attempts=1,
                    artifacts=list(self.DELIVERABLES),
                    token_usage={"provider": "groq", "model": usage.get("model") or self.gate1_model,
                                 "calls": llm_totals["llm_calls"], "total_tokens": llm_totals["llm_tokens"],
                                 "latency_ms": llm_totals["llm_latency_ms"], "telemetry": final_telemetry},
                )
        sm.save(st)
        mandatory = count(lambda r: r.priority == RequirementPriority.MANDATORY)
        sm.append_event("QUALIFICATION_GENERATED", {
            "rfp_id": rfp_id, "recommendation": validated_report.recommendation, "mandatory_count": mandatory,
            "desirable_count": len(reqs) - mandatory, "validator_warnings": validator_warnings,
            "artifacts": list(self.DELIVERABLES), "telemetry": final_telemetry,
        })
        return QualificationRunResult(
            rfp_id=rfp_id,
            recommendation=validated_report.recommendation,
            validator_warnings=validator_warnings,
            artifacts_written=list(self.DELIVERABLES),
            overview_path=str(overview_path),
            qualification_json_path=str(json_path),
            mandatory_count=mandatory,
            desirable_count=len(reqs) - mandatory,
            green_count=count(lambda r: r.status == TrafficLight.GREEN),
            yellow_count=count(lambda r: r.status == TrafficLight.YELLOW),
            red_count=count(lambda r: r.status == TrafficLight.RED),
            pack_estimated_tokens=pack.estimated_tokens,
            llm_tokens=llm_totals["llm_tokens"],
            llm_latency_ms=llm_totals["llm_latency_ms"],
            execution_telemetry=final_telemetry,
        )

    def recheck_facts(self, rfp_id: str) -> Optional[Dict[str, Any]]:
        """Re-evaluates an open Gate 1 report's stored fact criteria against the current company knowledge
        (local, no LLM). Requirements whose verdicts changed get a new status; the change is recorded in the
        report and shown in the overview. Returns None when there is nothing to re-check (no report, Gate 1
        already approved, or already checked against this knowledge build)."""
        ws_dir = self.root_dir / "workspaces" / rfp_id
        json_path = ws_dir / "artifacts" / "01_qualification.json"
        if not json_path.is_file() or not (ws_dir / "state.json").is_file():
            return None
        sm = StateManager(ws_dir)
        st = sm.load()
        gate = st.stage_runs.get(PipelineStage.QUALIFICATION.value)
        if st.current_stage != PipelineStage.QUALIFICATION or (gate is not None and gate.status == StageRunStatus.COMPLETED):
            return None
        knowledge = self.pack_assembler.knowledge
        build = knowledge.manifest["signature"]
        report = QualificationReport.model_validate_json(json_path.read_text(encoding="utf-8"))
        facts = report.key_facts_and_figures
        if facts.get("knowledge_build") == build:
            return None

        checks: Dict[str, List[Dict[str, Any]]] = dict(facts.get("fact_checks") or {})
        changed: List[Dict[str, Any]] = []
        for item in report.requirements:
            previous = checks.get(item.req_id)
            if not previous:
                continue
            verdicts = self._check_criteria([v["criterion"] for v in previous])
            checks[item.req_id] = verdicts
            if [v["verdict"] for v in verdicts] == [v["verdict"] for v in previous]:
                continue
            before = item.status
            uploaded = [c for c in item.company_evidence if c.source_file.startswith("evidence/")]
            item.status, item.company_evidence, reason = self._apply_fact_checks(verdicts, item.status, uploaded)
            item.gap_reason = reason if item.status != TrafficLight.GREEN else None
            changed.append({"req_id": item.req_id, "before": before.value, "after": item.status.value,
                            "verdicts": [f"{v['criterion'].get('fact') or v['criterion'].get('facts')}: {v['verdict']}" for v in verdicts]})

        from engines.knowledge.pack import now_iso

        facts.update(fact_checks=checks, knowledge_build=build,
                     knowledge_recheck={"at": now_iso(), "from_build": facts.get("knowledge_build"), "to_build": build, "changed": changed})
        if changed:  # statuses moved: the verdict and the team's questions follow them (was left stale before)
            report.recommendation = verdict_for(report.requirements)
            _drop_settled_gaps(report)
            _ensure_open_questions(report)
            st.qualification_decision = report.recommendation
        scrub = knowledge.view(PROFILE).scrub_text
        report = QualificationReport.model_validate_json(scrub(report.model_dump_json(indent=2)))
        overview_path = ws_dir / "artifacts" / "01_overview_and_gaps.md"
        json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        overview_path.write_text(scrub(self._render_overview_and_gaps_md(report, [])).strip() + "\n", encoding="utf-8")
        for name, file in (("01_overview_and_gaps.md", overview_path), ("01_qualification.json", json_path)):
            st.artifact_hashes[name] = compute_sha256(file)
        sm.save(st)
        sm.append_event("KNOWLEDGE_RECHECKED", {"rfp_id": rfp_id, "knowledge_build": build, "changed": changed})
        return {"rfp_id": rfp_id, "changed": changed}


class PreliminaryVerdict:
    """Runs `QualificationEngine.preliminary` in the background while a tender is read. Feed it the reader's events
    (`on_event`): each document whose most relevant pages are read starts a run on every such page so far, up to
    `verdict.preliminary_max_runs`; a run asked for while one is going waits and then sees all pages; the latest
    result wins. `close()` drops anything that finishes after the final verdict."""

    def __init__(self, engine: QualificationEngine, *, title: str, on_result: Callable[[Dict[str, Any]], None]) -> None:
        self.engine, self.title, self.on_result = engine, title, on_result
        self.max_runs = max(1, int(engine.verdict_cfg.get("preliminary_max_runs") or 2))
        self.result: Optional[Dict[str, Any]] = None
        self._docs: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._runs = 0
        self._pending = False
        self._closed = False
        self._thread: Optional[threading.Thread] = None

    @classmethod
    def create(cls, root_dir: Path | str, *, title: str, on_result: Callable[[Dict[str, Any]], None],
               groq_client: Optional[GroqClient] = None) -> Optional["PreliminaryVerdict"]:
        """None when turned off (`verdict.preliminary`) or no model can be reached (no key; tests without a client)."""
        import os

        engine = QualificationEngine(root_dir, groq_client=groq_client)
        if not engine.verdict_cfg.get("preliminary", True):
            return None
        if not engine.groq_client.is_configured() or (groq_client is None and os.environ.get("PYTEST_CURRENT_TEST")):
            return None
        return cls(engine, title=title, on_result=on_result)

    def on_event(self, kind: str, data: Dict[str, Any]) -> None:
        if kind != "priority_ready" or not str(data.get("markdown") or "").strip():
            return
        with self._lock:
            self._docs[str(data.get("document") or len(self._docs))] = data
            if self._closed or self._runs >= self.max_runs:
                return
            if self._thread is not None and self._thread.is_alive():
                self._pending = True
                return
            self._runs += 1
            self._thread = threading.Thread(target=self._loop, name="preliminary-verdict", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        from server.llm.groq_client import llm_context

        while True:
            with self._lock:
                docs = list(self._docs.items())
            text = "\n\n".join(f"## [Document: {name}]\n{d['markdown']}" for name, d in docs)
            try:
                with llm_context(step="preliminary_verdict", document=self.title):
                    result = self.engine.preliminary(text, title=self.title,
                                                     pages_read=sum(int(d.get("pages") or 0) for _, d in docs),
                                                     pages_total=sum(int(d.get("pages_total") or 0) for _, d in docs))
            except Exception as exc:  # a preliminary check never stops the reading or the final verdict
                result = {"preliminary": True, "error": str(exc)[:300]}
            with self._lock:
                if self._closed:
                    return
                if not result.get("error") or self.result is None:
                    self.result = result
                self.on_result(result)  # under the lock: nothing is reported after close()
                if not self._pending or self._closed or self._runs >= self.max_runs:
                    self._pending = False
                    return
                self._pending = False
                self._runs += 1

    def close(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._closed = True
            return self.result


def recheck_open_bids(root_dir: Path | str, *, knowledge: Optional[Knowledge] = None) -> List[Dict[str, Any]]:
    """After company knowledge changes: re-checks every bid still at Gate 1 (see `recheck_facts`).
    One failing workspace does not stop the others; its error is reported."""
    root = Path(root_dir).resolve()
    workspaces = root / "workspaces"
    if not workspaces.is_dir():
        return []
    engine = QualificationEngine(root, knowledge=knowledge)
    results: List[Dict[str, Any]] = []
    for ws_dir in sorted(p for p in workspaces.iterdir() if p.is_dir()):
        try:
            result = engine.recheck_facts(ws_dir.name)
        except Exception as exc:  # noqa: BLE001 - reported per workspace
            result = {"rfp_id": ws_dir.name, "error": str(exc)}
        if result is not None:
            results.append(result)
    return results
