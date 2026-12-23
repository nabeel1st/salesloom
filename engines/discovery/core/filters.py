"""Pluggable Relevance Filter Pipeline & Level 1 Deterministic Domain Gate.

Domain keywords are loaded dynamically from `engines/discovery/config/dictionaries.yaml`
(via `DiscoveryDictionaries`) rather than hardcoded lists.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple
from urllib.parse import unquote, urlparse

from engines.discovery.core.capabilities import (
    StructuredCompanyProfile,
    compute_capability_and_semantic_signals,
    load_structured_company_profile,
)
from engines.discovery.core.schemas import (
    DiscoveryDictionaries,
    DomainFilterStatus,
    DomainFilterVerdict,
    ExclusionFinding,
    RelevanceSignalBreakdown,
    ScrapedListing,
)


class RelevanceFilterProtocol(Protocol):
    def __call__(
        self,
        listing: ScrapedListing,
        cfg: Optional[Dict[str, Any]] = None,
        *,
        today: Optional[date] = None,
        ignore_expiry: Optional[bool] = None,
        dictionaries: Optional[DiscoveryDictionaries] = None,
    ) -> DomainFilterVerdict: ...


_RELEVANCE_FILTER_REGISTRY: Dict[str, RelevanceFilterProtocol] = {}


def register_relevance_filter(name: str, fn: RelevanceFilterProtocol) -> None:
    clean = name.strip().lower()
    if not clean:
        raise ValueError("Filter name cannot be empty.")
    _RELEVANCE_FILTER_REGISTRY[clean] = fn


def list_relevance_filters() -> List[str]:
    return sorted(_RELEVANCE_FILTER_REGISTRY)


def evaluate_listing_pipeline(
    listing: ScrapedListing,
    cfg: Optional[Dict[str, Any]] = None,
    *,
    today: Optional[date] = None,
    ignore_expiry: Optional[bool] = None,
    dictionaries: Optional[DiscoveryDictionaries] = None,
    focus_keywords: Optional[List[str]] = None,
) -> DomainFilterVerdict:
    """Runs ordered `active_filters` from `config.yaml`, stopping on IGNORED verdict."""
    active = (cfg or {}).get("level1_domain_filter", {}).get("active_filters") or ["keyword_l1"]
    effective_cfg = cfg
    clean_focus = [str(k).strip() for k in (focus_keywords or []) if str(k).strip()]
    if clean_focus:
        effective_cfg = {**(cfg or {}), "level1_domain_filter": {**((cfg or {}).get("level1_domain_filter") or {}), "focus_keywords": clean_focus}}

    verdict: Optional[DomainFilterVerdict] = None
    for key in active:
        fn = _RELEVANCE_FILTER_REGISTRY.get(str(key).strip().lower())
        if fn is None:
            raise KeyError(f"Unknown relevance filter '{key}'. Registered: {', '.join(list_relevance_filters())}")
        verdict = fn(listing, effective_cfg, today=today, ignore_expiry=ignore_expiry, dictionaries=dictionaries)
        if verdict.status == DomainFilterStatus.IGNORED_OUT_OF_DOMAIN:
            return verdict
    assert verdict is not None
    return verdict


_ORDINAL_SUFFIX_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\b", re.I)
_TIME_SUFFIX_RE = re.compile(r"\s+\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM)?$", re.I)
_MONTH_ALIAS_MAP = {
    "sept": "Sep",
    "june": "Jun",
    "july": "Jul",
    "april": "Apr",
    "march": "Mar",
}


_WEEKDAY_PREFIX_RE = re.compile(r"^(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?,?\s+", re.I)


def parse_tender_date(raw: Optional[str]) -> Optional[date]:
    text = re.sub(r"\s+", " ", (raw or "")).strip()
    text = _WEEKDAY_PREFIX_RE.sub("", text)  # "Thursday, December 31, 2026" -> "December 31, 2026"
    if not text:
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}[T\s]", text):
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            pass
    normalized = _TIME_SUFFIX_RE.sub("", text).strip()
    normalized = _ORDINAL_SUFFIX_RE.sub(r"\1", normalized).replace(",", " ")
    for long_tok, short_tok in _MONTH_ALIAS_MAP.items():
        normalized = re.sub(rf"\b{long_tok}\b\.?", short_tok, normalized, flags=re.I)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%d-%b-%Y",
        "%d-%b-%y",
        "%d %b %Y",
        "%d %b %y",
        "%d %B %Y",
        "%d %B %y",
        "%b %d %Y",
        "%B %d %Y",
    ):
        try:
            return datetime.strptime(normalized, fmt).date()
        except ValueError:
            continue
    return None


def _parse_deadline_date(raw: Optional[str]) -> Optional[date]:
    return parse_tender_date(raw)


_ORG_AMBIGUOUS_SKIP = {"security", "data", "it", "system", "systems", "digital", "portal", "web", "network", "service"}


def _match_terms(text: str, terms: List[str]) -> List[str]:
    hits: List[str] = []
    for raw_term in terms:
        term = raw_term.strip()
        if not term:
            continue
        suffix = r"s?" if term[-1].isalnum() and not term.lower().endswith("s") else ""
        if re.search(rf"(?<!\w){re.escape(term)}{suffix}(?!\w)", text, re.I):
            hits.append(term)
    return hits


def _field_weighted_matches(
    field_texts: Dict[str, str],
    terms: List[str],
    *,
    skip_generic_in_org: bool = False,
) -> Tuple[List[str], List[str], float]:
    """Matches positive/negative terms per field and returns `(unique_hits, matched_fields, weighted_score)`."""
    weights = {"title": 1.0, "category": 0.85, "attachments": 0.80, "summary": 0.70, "organization": 0.25}
    hits_ordered: List[str] = []
    hits_seen: set[str] = set()
    fields_seen: List[str] = []
    best_weight_by_term: Dict[str, float] = {}

    for fname, ftxt in field_texts.items():
        if not ftxt:
            continue
        candidate_terms = [
            t for t in terms
            if not (skip_generic_in_org and fname == "organization" and t.strip().lower() in _ORG_AMBIGUOUS_SKIP)
        ]
        f_hits = _match_terms(ftxt, candidate_terms)
        if f_hits and fname not in fields_seen:
            fields_seen.append(fname)
        for h in f_hits:
            hl = h.lower()
            best_weight_by_term[hl] = max(best_weight_by_term.get(hl, 0.0), weights.get(fname, 0.5))
            if hl not in hits_seen:
                hits_seen.add(hl)
                hits_ordered.append(h)

    score = min(1.0, sum(best_weight_by_term.values()) * 0.24)
    return hits_ordered, fields_seen, round(score, 3)


# The Stage 1 match score: a weighted mean of five signals, each on 0..1, so a tender only nears 100% when every
# signal is strong. Keywords and concrete tech terms saturate (the 5th term adds less than the 1st); semantic
# similarity is rescaled from the band it actually spans (about 0.5-0.8 on real tenders), where raw it would add a
# near-constant to every score. A mild curve (power 0.75) spreads the middle of the range.
L1_SCORE_WEIGHTS = {"keywords": 0.35, "concrete": 0.20, "capability": 0.20, "semantic": 0.15, "context": 0.10}
L1_SEMANTIC_BAND = (0.50, 0.80)
_KEYWORD_SCORE_PER_TERM = 0.24  # `_field_weighted_matches`: score = sum of field weights x 0.24
# Match tiers on this scale (the frontend mirrors them): the best fits score about 0.6-0.85, a typical in-domain
# tender about 0.4.
L1_MATCH_STRONG = 0.60
L1_MATCH_MODERATE = 0.35


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x or 0.0)))


def l1_score_signals(*, inc: List[str], concrete_hits: set[str], keyword_score: Optional[float] = None,
                     capability_score: float = 0.0, semantic_score: float = 0.0, context_score: float = 0.0) -> Dict[str, float]:
    """The five Stage 1 signals on 0..1 (see L1_SCORE_WEIGHTS)."""
    term_mass = (keyword_score / _KEYWORD_SCORE_PER_TERM if keyword_score is not None
                 else len({t.lower().strip() for t in inc if str(t).strip()}))
    lo, hi = L1_SEMANTIC_BAND
    return {
        "keywords": 1 - math.exp(-0.45 * term_mass),
        "concrete": 1 - math.exp(-0.6 * len(concrete_hits)),
        "capability": _clamp01(capability_score),
        "semantic": _clamp01((float(semantic_score or 0.0) - lo) / (hi - lo)),
        "context": _clamp01(context_score),
    }


def _compute_l1_score(
    *,
    inc: List[str],
    exc: List[str],
    concrete_hits: set[str],
    status: DomainFilterStatus,
    keyword_score: Optional[float] = None,
    capability_score: float = 0.0,
    semantic_score: float = 0.0,
    context_score: float = 0.0,
) -> float:
    """The Stage 1 match score (0.00-0.99): weighted signals, curved; manual-review tenders lose a little per
    contextual exclude term and stay below 0.75."""
    if status == DomainFilterStatus.IGNORED_OUT_OF_DOMAIN:
        return 0.0
    signals = l1_score_signals(inc=inc, concrete_hits=concrete_hits, keyword_score=keyword_score,
                               capability_score=capability_score, semantic_score=semantic_score, context_score=context_score)
    score = sum(L1_SCORE_WEIGHTS[k] * v for k, v in signals.items()) ** 0.75
    if status == DomainFilterStatus.NEEDS_MANUAL_DOMAIN_REVIEW:
        return round(min(0.74, max(0.0, score - min(0.15, len(exc) * 0.05))), 3)
    return round(min(0.99, score), 3)


def rescore_l1_verdict(verdict: DomainFilterVerdict, concrete_terms: Optional[set[str]] = None) -> float:
    """A stored verdict's score under the current formula, from the signals it already holds (no re-screening)."""
    concrete = concrete_terms if concrete_terms is not None else {
        t.lower() for t in DiscoveryDictionaries().domain_keywords.concrete_tech_terms}
    s = verdict.signal_breakdown
    inc = list(verdict.matched_include_terms or [])
    return _compute_l1_score(
        inc=inc, exc=list(verdict.matched_exclude_terms or []), concrete_hits={t.lower() for t in inc} & concrete,
        status=verdict.status, keyword_score=(s.keyword_score or None) if s else None,
        capability_score=s.capability_score if s else 0.0, semantic_score=s.semantic_score if s else 0.0,
        context_score=s.context_score if s else 0.0)


def backfill_l1_score_from_metadata(title: str, category: str, l1_reason: str) -> Tuple[float, List[str]]:
    """Derives Stage 1 deterministic match score and matched terms for legacy DB rows."""
    dicts = DiscoveryDictionaries()
    terms: List[str] = []
    m_terms = re.search(r"Matched in-domain terms:\s*([^\.\n]+)", l1_reason or "", re.I)
    if m_terms:
        terms = [t.strip() for t in m_terms.group(1).split(",") if t.strip()]
    else:
        m_mix = re.search(r"in-domain\s*\(([^)]+)\)", l1_reason or "", re.I)
        if m_mix:
            terms = [t.strip() for t in m_mix.group(1).split(",") if t.strip()]
    corpus = f"{title} {category}".strip()
    if not terms:
        terms = _match_terms(corpus, list(dicts.domain_keywords.include))
    exc = _match_terms(corpus, list(dicts.domain_keywords.exclude))
    concrete_set = {t.lower() for t in dicts.domain_keywords.concrete_tech_terms}
    concrete_hits = {t.lower() for t in terms} & concrete_set
    status = (
        DomainFilterStatus.NEEDS_MANUAL_DOMAIN_REVIEW
        if "manual confirmation" in (l1_reason or "").lower()
        else DomainFilterStatus.CANDIDATE_IN_DOMAIN
    )
    score = _compute_l1_score(
        inc=terms,
        exc=exc,
        concrete_hits=concrete_hits,
        status=status,
    )
    return score, terms


def evaluate_domain_relevance(
    listing: ScrapedListing,
    cfg: Optional[Dict[str, Any]] = None,
    *,
    today: Optional[date] = None,
    ignore_expiry: Optional[bool] = None,
    dictionaries: Optional[DiscoveryDictionaries] = None,
    company_profile: Optional[StructuredCompanyProfile] = None,
) -> DomainFilterVerdict:
    """Level 1 hybrid multi-signal relevance gate (field-aware keywords + company capabilities + BGE semantics + contextual exclusions)."""
    l1 = (cfg or {}).get("level1_domain_filter", {})
    thresh = l1.get("provisional_thresholds") or {}
    thresholds_provisional = not bool(thresh.get("thresholds_validated", False))
    sem_cand_min = float(thresh.get("semantic_candidate_min", 0.68))
    sem_rev_min = float(thresh.get("semantic_review_min", 0.56))
    cap_cand_min = float(thresh.get("capability_candidate_min", 0.35))
    enable_semantic = bool(l1.get("enable_semantic", True))

    dicts = dictionaries or DiscoveryDictionaries()
    enforce_expiry = not ignore_expiry if ignore_expiry is not None else bool(l1.get("skip_expired_deadlines", True))
    ref_today = today or date.today()
    deadline_dt = _parse_deadline_date(listing.deadline)
    if enforce_expiry and deadline_dt is not None and deadline_dt < ref_today:
        return DomainFilterVerdict(
            status=DomainFilterStatus.IGNORED_OUT_OF_DOMAIN,
            reason=f"Tender deadline expired ({deadline_dt.isoformat()} < {ref_today.isoformat()}).",
            signal_breakdown=RelevanceSignalBreakdown(
                date_status="expired",
                confidence_level="high",
                thresholds_provisional=thresholds_provisional,
            ),
        )

    stale_days = int(l1.get("stale_published_max_age_days", 150))
    pub_dt = _parse_deadline_date(listing.published_date)
    if enforce_expiry and deadline_dt is None and pub_dt is not None and pub_dt < (ref_today - timedelta(days=stale_days)):
        return DomainFilterVerdict(
            status=DomainFilterStatus.IGNORED_OUT_OF_DOMAIN,
            reason=f"Historical tender archive expired (published {pub_dt.isoformat()}).",
            signal_breakdown=RelevanceSignalBreakdown(
                date_status="stale_undated",
                confidence_level="high",
                thresholds_provisional=thresholds_provisional,
            ),
        )

    date_status = (
        getattr(listing, "date_confidence", "valid")
        if getattr(listing, "date_confidence", "extracted") in ("ambiguous", "missing")
        else ("valid" if deadline_dt is not None else "missing")
    )

    att_hints = " ".join(
        re.sub(r"[-_]+", " ", unquote(Path(urlparse(u).path).stem))
        for u in (listing.attachment_urls or [])[:3]
    )
    title_clean = re.sub(r"\b(?:on|via|through)\s+epads(?:\s+portal)?\b", "", listing.title or "", flags=re.I).strip()
    field_texts = {
        "title": title_clean,
        "category": (listing.category or "").strip(),
        "attachments": att_hints.strip(),
        "summary": (listing.summary or "").strip(),
        "organization": (listing.organization or "").strip(),
    }

    focus_terms = [str(k).strip() for k in (l1.get("focus_keywords") or []) if str(k).strip()]
    include_terms = focus_terms if focus_terms else list(l1.get("include_keywords") or dicts.domain_keywords.include)
    inc, inc_fields, keyword_score = _field_weighted_matches(field_texts, include_terms, skip_generic_in_org=True)
    exclude_list = list(l1.get("exclude_keywords") or dicts.domain_keywords.exclude)
    exc, exc_fields, _ = _field_weighted_matches(field_texts, exclude_list, skip_generic_in_org=False)
    amb_surface = " | ".join(p for p in (title_clean, field_texts["category"], att_hints) if p)
    amb = _match_terms(amb_surface, list(l1.get("ambiguous_review_keywords") or dicts.domain_keywords.ambiguous_review))

    if focus_terms and not inc:
        return DomainFilterVerdict(
            status=DomainFilterStatus.IGNORED_OUT_OF_DOMAIN,
            matched_exclude_terms=exc,
            reason=f"Did not match sweep focus keywords ({', '.join(focus_terms[:5])}).",
            signal_breakdown=RelevanceSignalBreakdown(
                date_status=date_status,
                confidence_level="high",
                thresholds_provisional=thresholds_provisional,
            ),
        )

    hard_notice_terms = {t.lower() for t in dicts.domain_keywords.hard_notice_exclude}
    hard_notice_hits = [t for t in exc if t.lower() in hard_notice_terms]
    if hard_notice_hits:
        findings = [
            ExclusionFinding(
                rule="hard_notice_exclude",
                matched_text=t,
                matched_field=exc_fields[0] if exc_fields else "title",
                definitive=True,
                reason="Non-biddable or cancelled procurement notice.",
            )
            for t in hard_notice_hits
        ]
        return DomainFilterVerdict(
            status=DomainFilterStatus.IGNORED_OUT_OF_DOMAIN,
            matched_exclude_terms=exc,
            exclusion_findings=findings,
            reason=f"Non-biddable notice excluded: {', '.join(hard_notice_hits)}.",
            signal_breakdown=RelevanceSignalBreakdown(
                date_status=date_status,
                confidence_level="high",
                thresholds_provisional=thresholds_provisional,
            ),
        )

    url_path = urlparse(listing.detail_url or "").path.lower()
    if re.search(
        r"/(?:digital-banking|mobile-banking|internet-banking|digital-onboarding|zarai-rehnuma[^/]*|"
        r"accounts|loans|cards|about-us|board-of-directors|atm-branch-locator|"
        r"customer-complaints|customer-awareness|glossary|hr-intranet|forms-applications|csr|investor-relations|"
        r"contact-directory|contact-us|faqs?|branch-network|branche?-locator|islamic-banking|"
        r"unclaimed-deposits|right-of-access|credit-rating|women-financial-services|financial-inclusion|floriculture)(?:/|$)",
        url_path,
    ) or url_path.endswith("/index.aspx"):
        return DomainFilterVerdict(
            status=DomainFilterStatus.IGNORED_OUT_OF_DOMAIN,
            reason=f"Non-tender retail/informational page excluded ({url_path}).",
            signal_breakdown=RelevanceSignalBreakdown(
                date_status=date_status,
                confidence_level="high",
                thresholds_provisional=thresholds_provisional,
            ),
        )

    physical_terms = {t.lower() for t in dicts.domain_keywords.physical_scope_terms}
    concrete_tech_terms = {t.lower() for t in dicts.domain_keywords.concrete_tech_terms}
    inc_low = {t.lower() for t in inc}
    exc_low = {t.lower() for t in exc}
    title_exc_low = {t.lower() for t in _match_terms(title_clean, exclude_list)}
    effective_concrete = {
        t for t in (inc_low & concrete_tech_terms)
        if not (t == "storage" and "storage shed" in exc_low)
        and not (t == "network" and "roads network" in exc_low)
        and not (t == "portal" and any(p in exc_low for p in ("safety helmet", "safety shoe", "safety shoes")))
    }

    # Build contextual vs definitive exclusion findings
    exclusion_findings: List[ExclusionFinding] = []
    for ex_term in exc:
        in_title = ex_term.lower() in title_exc_low
        is_definitive = bool(in_title and not effective_concrete)
        exclusion_findings.append(
            ExclusionFinding(
                rule="physical_scope_exclude" if ex_term.lower() in physical_terms else "domain_exclude",
                matched_text=ex_term,
                matched_field="title" if in_title else (exc_fields[0] if exc_fields else "summary"),
                definitive=is_definitive,
                reason="Exclude keyword appears in primary title." if in_title else "Exclude keyword appears outside title; contextual review advised if IT signals exist.",
            )
        )

    if any(t in physical_terms for t in title_exc_low) and not effective_concrete:
        return DomainFilterVerdict(
            status=DomainFilterStatus.IGNORED_OUT_OF_DOMAIN,
            matched_exclude_terms=exc,
            exclusion_findings=exclusion_findings,
            reason=f"Physical/non-IT scope excluded ({', '.join(exc[:4])}) without concrete tech equipment/software.",
            signal_breakdown=RelevanceSignalBreakdown(
                date_status=date_status,
                confidence_level="high",
                thresholds_provisional=thresholds_provisional,
            ),
        )

    profile = company_profile if company_profile is not None else load_structured_company_profile()
    cap_score, sem_score, matched_caps, matched_oems, cap_evidence, sem_mode = compute_capability_and_semantic_signals(
        field_texts=field_texts,
        profile=profile,
        enable_semantic=enable_semantic,
        scoring=l1.get("capability_scoring"),
    )

    context_score = round(
        min(
            1.0,
            (0.25 if field_texts["category"] else 0.0)
            + (0.25 if field_texts["attachments"] else 0.0)
            + (0.25 if len(field_texts["summary"]) >= 40 else 0.0)
            + (0.25 if field_texts["organization"] else 0.0),
        ),
        3,
    )

    supporting_evidence = list(cap_evidence)
    if inc:
        supporting_evidence.append(f"keywords({','.join(inc_fields)}): {', '.join(inc[:5])}")

    if any(t in physical_terms for t in exc_low) and not effective_concrete and cap_score < cap_cand_min:
        return DomainFilterVerdict(
            status=DomainFilterStatus.IGNORED_OUT_OF_DOMAIN,
            matched_exclude_terms=exc,
            exclusion_findings=exclusion_findings,
            reason=f"Physical/non-IT scope excluded ({', '.join(exc[:4])}) without concrete tech equipment/software.",
            signal_breakdown=RelevanceSignalBreakdown(
                keyword_score=keyword_score,
                semantic_score=sem_score,
                capability_score=cap_score,
                context_score=context_score,
                date_status=date_status,
                confidence_level="high",
                matched_fields=inc_fields,
                matched_capabilities=matched_caps,
                matched_oems_or_tech=matched_oems,
                supporting_evidence=supporting_evidence[:10],
                thresholds_provisional=thresholds_provisional,
            ),
        )

    has_positive = bool(inc) or cap_score >= cap_cand_min
    has_tech_anchor = bool(inc) or bool(matched_oems) or bool(att_hints) or cap_score >= cap_cand_min
    has_ambig_only = bool(amb and (not inc or "hardware" in " ".join(field_texts.values()).lower()))
    is_semantic_borderline = not has_positive and not exc and sem_score >= sem_rev_min and (sem_mode != "lexical_fallback" or sem_score >= 0.45)

    # Borderline / contextual conflict / ambiguous / unanchored semantic -> route to Manual Review
    if (
        (has_positive and exc)
        or has_ambig_only
        or (is_semantic_borderline and (sem_score < sem_cand_min or not has_tech_anchor))
    ):
        parts = [
            f"in-domain ({', '.join(inc[:3])})" if inc else "",
            f"capabilities ({', '.join(matched_caps[:2])})" if matched_caps else "",
            f"semantic ({sem_score:.2f})" if sem_score >= sem_rev_min else "",
            f"ambiguous ({', '.join(amb[:3])})" if amb else "",
            f"contextual exclude ({', '.join(exc[:3])})" if exc else "",
        ]
        st = DomainFilterStatus.NEEDS_MANUAL_DOMAIN_REVIEW
        return DomainFilterVerdict(
            status=st,
            score_hint=_compute_l1_score(
                inc=inc,
                exc=exc,
                concrete_hits=effective_concrete,
                status=st,
                keyword_score=keyword_score,
                capability_score=cap_score,
                semantic_score=sem_score,
                context_score=context_score,
            ),
            matched_include_terms=inc,
            matched_exclude_terms=exc,
            exclusion_findings=exclusion_findings,
            reason=f"Mixed/borderline relevance ({'; '.join(p for p in parts if p)}); queued for manual confirmation.",
            signal_breakdown=RelevanceSignalBreakdown(
                keyword_score=keyword_score,
                semantic_score=sem_score,
                capability_score=cap_score,
                context_score=context_score,
                date_status=date_status,
                confidence_level="medium",
                matched_fields=inc_fields,
                matched_capabilities=matched_caps,
                matched_oems_or_tech=matched_oems,
                supporting_evidence=supporting_evidence[:10],
                thresholds_provisional=thresholds_provisional,
            ),
        )

    # Clear Candidate via field-aware keywords, verified company capabilities/OEMs, or anchored strong semantic similarity
    if (has_positive and not exc) or (not exc and has_tech_anchor and sem_score >= sem_cand_min and len(title_clean.split()) >= 3):
        st = DomainFilterStatus.CANDIDATE_IN_DOMAIN
        combined_inc = inc or matched_oems[:5]
        reason_bits = []
        if inc:
            reason_bits.append(f"Matched in-domain terms ({', '.join(inc_fields or ['title'])}): {', '.join(inc[:5])}")
        if matched_caps:
            reason_bits.append(f"Capabilities: {', '.join(matched_caps[:2])}")
        if sem_score >= sem_rev_min and not inc:
            reason_bits.append(f"Semantic fit {sem_score:.2f} ({sem_mode})")
        return DomainFilterVerdict(
            status=st,
            score_hint=_compute_l1_score(
                inc=combined_inc,
                exc=[],
                concrete_hits=effective_concrete,
                status=st,
                keyword_score=keyword_score if inc else None,
                capability_score=cap_score,
                semantic_score=sem_score,
                context_score=context_score,
            ),
            matched_include_terms=combined_inc,
            reason=f"{'; '.join(reason_bits)}." if reason_bits else "Matched verified company capabilities.",
            signal_breakdown=RelevanceSignalBreakdown(
                keyword_score=keyword_score,
                semantic_score=sem_score,
                capability_score=cap_score,
                context_score=context_score,
                date_status=date_status,
                confidence_level="high" if (inc or cap_score >= 0.5) else "medium",
                matched_fields=inc_fields,
                matched_capabilities=matched_caps,
                matched_oems_or_tech=matched_oems,
                supporting_evidence=supporting_evidence[:10],
                thresholds_provisional=thresholds_provisional,
            ),
        )

    if exc:
        return DomainFilterVerdict(
            status=DomainFilterStatus.IGNORED_OUT_OF_DOMAIN,
            matched_exclude_terms=exc,
            exclusion_findings=exclusion_findings,
            reason=f"Excluded out-of-domain scope: {', '.join(exc[:5])}.",
            signal_breakdown=RelevanceSignalBreakdown(
                keyword_score=keyword_score,
                semantic_score=sem_score,
                capability_score=cap_score,
                context_score=context_score,
                date_status=date_status,
                confidence_level="high",
                matched_fields=inc_fields,
                matched_capabilities=matched_caps,
                matched_oems_or_tech=matched_oems,
                supporting_evidence=supporting_evidence[:10],
                thresholds_provisional=thresholds_provisional,
            ),
        )

    return DomainFilterVerdict(
        status=DomainFilterStatus.IGNORED_OUT_OF_DOMAIN,
        reason="No IT/Software/Cloud/AI domain keywords or company capability match above threshold.",
        signal_breakdown=RelevanceSignalBreakdown(
            keyword_score=keyword_score,
            semantic_score=sem_score,
            capability_score=cap_score,
            context_score=context_score,
            date_status=date_status,
            confidence_level="medium" if sem_score >= 0.40 else "high",
            matched_fields=inc_fields,
            matched_capabilities=matched_caps,
            matched_oems_or_tech=matched_oems,
            supporting_evidence=supporting_evidence[:10],
            thresholds_provisional=thresholds_provisional,
        ),
    )


def resolve_borderline_with_llm(
    listing: ScrapedListing,
    verdict: DomainFilterVerdict,
    *,
    profile: Optional[StructuredCompanyProfile] = None,
    llm_complete_fn: Optional[Callable[[str], str]] = None,
) -> DomainFilterVerdict:
    """Selectively clarifies ONLY borderline `NEEDS_MANUAL_DOMAIN_REVIEW` listings using verified company context."""
    if verdict.status != DomainFilterStatus.NEEDS_MANUAL_DOMAIN_REVIEW or llm_complete_fn is None:
        return verdict
    active_prof = profile or load_structured_company_profile()
    cap_summary = "; ".join(d.domain_name for d in active_prof.domains) if active_prof else "Enterprise IT, Software, Hardware & Data Center"
    prompt = (
        "Classify this borderline procurement notice strictly using the provided evidence.\n"
        "Return ONLY JSON: {\"decision\": \"CANDIDATE_IN_DOMAIN|NEEDS_MANUAL_DOMAIN_REVIEW|IGNORED_OUT_OF_DOMAIN\", \"reason\": \"...\"}\n"
        f"Verified Company Capabilities: {cap_summary}\n"
        f"Title: {listing.title}\nCategory: {listing.category}\nOrganization: {listing.organization}\n"
        f"Summary: {(listing.summary or '')[:400]}\nAttachments: {', '.join((listing.attachment_urls or [])[:3])}"
    )
    try:
        raw = llm_complete_fn(prompt)
        parsed = json.loads(raw[raw.find("{") : raw.rfind("}") + 1])
        dec_str = str(parsed.get("decision") or "").strip().upper()
        reason_str = str(parsed.get("reason") or "").strip()
        if dec_str in (
            DomainFilterStatus.CANDIDATE_IN_DOMAIN.value,
            DomainFilterStatus.NEEDS_MANUAL_DOMAIN_REVIEW.value,
            DomainFilterStatus.IGNORED_OUT_OF_DOMAIN.value,
        ):
            new_status = DomainFilterStatus(dec_str)
            return verdict.model_copy(
                update={
                    "status": new_status,
                    "reason": f"[Selective LLM Review] {reason_str or verdict.reason}",
                }
            )
    except Exception:
        pass
    return verdict


def evaluate_l1_benchmark(
    samples: Sequence[Tuple[ScrapedListing, str]],
    cfg: Optional[Dict[str, Any]] = None,
    *,
    dictionaries: Optional[DiscoveryDictionaries] = None,
    company_profile: Optional[StructuredCompanyProfile] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """Measures precision, recall, F1, false-negative rate, and portal breakdown against labelled L1 samples.

    Each tuple is `(ScrapedListing, expected_label)` where `expected_label` is `'relevant'` or `'irrelevant'`.
    Both `CANDIDATE_IN_DOMAIN` and `NEEDS_MANUAL_DOMAIN_REVIEW` count as retained (non-rejected) for recall.
    """
    t0 = time.monotonic()
    tp = fp = tn = fn = cand_cnt = rev_cnt = ign_cnt = 0
    per_portal: Dict[str, Dict[str, int]] = {}

    for listing, expected in samples:
        exp_rel = str(expected).strip().lower() == "relevant"
        verdict = evaluate_domain_relevance(
            listing,
            cfg,
            today=today,
            dictionaries=dictionaries,
            company_profile=company_profile,
        )
        pred_rel = verdict.status != DomainFilterStatus.IGNORED_OUT_OF_DOMAIN
        if verdict.status == DomainFilterStatus.CANDIDATE_IN_DOMAIN:
            cand_cnt += 1
        elif verdict.status == DomainFilterStatus.NEEDS_MANUAL_DOMAIN_REVIEW:
            rev_cnt += 1
        else:
            ign_cnt += 1

        pb = per_portal.setdefault(listing.portal_id, {"tp": 0, "fp": 0, "tn": 0, "fn": 0, "total": 0})
        pb["total"] += 1
        if exp_rel and pred_rel:
            tp += 1
            pb["tp"] += 1
        elif not exp_rel and pred_rel:
            fp += 1
            pb["fp"] += 1
        elif not exp_rel and not pred_rel:
            tn += 1
            pb["tn"] += 1
        else:
            fn += 1
            pb["fn"] += 1

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    fnr = fn / (tp + fn) if (tp + fn) else 0.0
    return {
        "total": len(samples),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "false_negative_rate": round(fnr, 4),
        "candidate_count": cand_cnt,
        "manual_review_count": rev_cnt,
        "ignored_count": ign_cnt,
        "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
        "per_portal": per_portal,
    }


register_relevance_filter("keyword_l1", evaluate_domain_relevance)
