"""Company capability profile for L1 discovery relevance.

Built from the company knowledge engine (`engines/knowledge`): the capability domains, taxonomy labels
and OEM partnerships the internal privacy view may see. Nothing is hardcoded about the company.
Semantic similarity uses the same offline embedder as company search.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from engines.knowledge import KnowledgeNotBuilt, current_knowledge
from server.shared.search import Embedder

_TOKEN_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.+#/-]{1,}")
_STOP_TOKENS = {
    "and", "for", "with", "the", "from", "into", "all", "per", "based", "using", "via",
    "core", "enterprise", "services", "service", "support", "management", "solutions",
    "systems", "system", "platform", "platforms", "projects", "development", "supply",
    "installation", "large", "scale", "centralized", "restful", "in-app", "short-code", "multi",
}
# Defaults for `level1_domain_filter.capability_scoring` in engines/discovery/config/settings.yaml.
DEFAULT_SCORING: Dict[str, Any] = {
    "embedding_model": "BAAI/bge-small-en-v1.5",
    "field_weights": {"title": 1.0, "category": 0.85, "attachments": 0.8, "summary": 0.7, "organization": 0.3},
    "other_field_weight": 0.5,
    "long_term_weight": 0.28,
    "short_term_weight": 0.18,
    "long_term_min_chars": 4,
    "extra_domain_bonus": 0.12,
    "semantic_floor": 0.55,
    "lexical_floor": 0.35,
    "semantic_text_chars": 900,
}
_VECTOR_CACHE: Dict[str, Any] = {}
_VECTOR_LOCK = threading.Lock()


@dataclass(frozen=True)
class CapabilityDomainEntry:
    domain_id: str
    domain_name: str
    sub_capabilities: Tuple[str, ...]
    verified_oems_and_tech: Tuple[str, ...]
    match_terms: Tuple[str, ...]
    semantic_text: str
    source_ref: str


@dataclass(frozen=True)
class StructuredCompanyProfile:
    legal_name: str
    domains: Tuple[CapabilityDomainEntry, ...]
    oem_terms: Tuple[str, ...]
    signature: str


def _phrases(raw: str) -> List[str]:
    """`Next-Generation Firewalls (NGFW) & Perimeter Security` -> the phrase, NGFW, Perimeter Security."""
    inner = re.findall(r"\(([^)]+)\)", raw or "")
    outer = re.sub(r"\([^)]*\)", " ", raw or "")
    found = []
    for part in re.split(r"[,;/|&]| and ", outer) + [s for i in inner for s in re.split(r"[,;/]", i)]:
        phrase = re.sub(r"\s+", " ", part).strip(" -")
        if len(phrase) >= 2 and any(c.isalpha() for c in phrase) and phrase.lower() not in _STOP_TOKENS:
            found.append(phrase)
    return found


def _vendor(technology: str) -> List[str]:
    """The leading brand word of a product name: `Cisco Nexus 9000` -> Cisco (tenders rarely name exact models)."""
    first = (technology.split() or [""])[0]
    return [first] if len(first) >= 3 and first[0].isupper() and first.lower() not in _STOP_TOKENS else []


def _unique(values: Sequence[str]) -> Tuple[str, ...]:
    seen: Set[str] = set()
    return tuple(v for v in values if not (v.lower() in seen or seen.add(v.lower())))


def load_structured_company_profile(root_dir: Optional[Path | str] = None) -> Optional[StructuredCompanyProfile]:
    """The live knowledge build's capability profile, or None when knowledge has not been built.
    (`root_dir` is accepted for compatibility; the engine resolves its own paths.)"""
    try:
        knowledge = current_knowledge()
    except KnowledgeNotBuilt:
        return None
    view = knowledge.view("internal")
    visible = [r for r in knowledge.records if view.sees(r)]
    labels = {t["id"]: t["label"] for t in knowledge.pack["capabilities"]["taxonomy"]}
    oems = _unique([r.data["oem"] for r in visible if r.section == "capabilities.oem_partnerships" and r.data.get("oem")])

    domains = []
    for record in (r for r in visible if r.section == "capabilities.domains"):
        data = record.data
        subs = tuple(labels.get(c, c) for c in data.get("capability_ids") or [])
        tech = tuple(str(t) for t in data.get("technologies") or [])
        terms = _unique([p for raw in (data.get("name", ""),) + subs + tech for p in _phrases(raw)] + [v for t in tech for v in _vendor(t)])
        domains.append(CapabilityDomainEntry(
            domain_id=record.key,
            domain_name=str(data.get("name") or record.key),
            sub_capabilities=subs,
            verified_oems_and_tech=tech,
            match_terms=terms,
            semantic_text=f"{data.get('name', '')}. {data.get('description', '')} Capabilities: {'; '.join(subs)}. Stack: {', '.join(tech)}.",
            source_ref=f"company_pack#{record.pointer}",
        ))
    tech_terms = [v for d in domains for t in d.verified_oems_and_tech for v in _vendor(t) + _phrases(t)]
    return StructuredCompanyProfile(
        legal_name=str(knowledge.pack["company"].get("legal_name") or "Company"),
        domains=tuple(domains),
        oem_terms=_unique(list(oems) + tech_terms),
        signature=knowledge.manifest["signature"],
    )


def _domain_vectors(profile: StructuredCompanyProfile, embedder: Embedder, model_name: str) -> np.ndarray:
    key = f"{profile.signature}|{model_name}"
    with _VECTOR_LOCK:
        if key not in _VECTOR_CACHE:
            _VECTOR_CACHE.clear()
            _VECTOR_CACHE[key] = embedder.embed([d.semantic_text for d in profile.domains])
        return _VECTOR_CACHE[key]


def _lexical_cosine(text: str, target: str) -> float:
    t1 = {m.lower() for m in _TOKEN_RE.findall(text or "") if m.lower() not in _STOP_TOKENS}
    t2 = {m.lower() for m in _TOKEN_RE.findall(target or "") if m.lower() not in _STOP_TOKENS}
    if not t1 or not t2:
        return 0.0
    return len(t1 & t2) / math.sqrt(len(t1) * len(t2))


def compute_capability_and_semantic_signals(
    *,
    field_texts: Dict[str, str],
    profile: Optional[StructuredCompanyProfile],
    enable_semantic: bool = True,
    scoring: Optional[Dict[str, Any]] = None,
) -> Tuple[float, float, List[str], List[str], List[str], str]:
    """Capability fit, semantic similarity, matched domains, matched terms, evidence and semantic mode.
    `scoring` overrides DEFAULT_SCORING (from the discovery settings)."""
    if profile is None or not profile.domains:
        return 0.0, 0.0, [], [], [], "none"

    cfg = {**DEFAULT_SCORING, **(scoring or {})}
    embedding_model = str(cfg["embedding_model"])
    matched_domains: List[str] = []
    matched_terms: List[str] = []
    evidence: List[str] = []
    field_weights = {**DEFAULT_SCORING["field_weights"], **(cfg.get("field_weights") or {})}
    long_min = int(cfg["long_term_min_chars"])

    domain_scores: List[float] = []
    for dom in profile.domains:
        score = 0.0
        for term in dom.match_terms:
            pattern = rf"(?<!\w){re.escape(term)}(?!\w)"
            for fname, text in field_texts.items():
                if not text or (fname == "organization" and len(term) < long_min):
                    continue
                if re.search(pattern, text, re.I):
                    score += float(field_weights.get(fname, cfg["other_field_weight"])) * float(
                        cfg["long_term_weight"] if len(term) >= long_min else cfg["short_term_weight"])
                    if term.lower() not in {t.lower() for t in matched_terms}:
                        matched_terms.append(term)
                    evidence.append(f"{fname}: '{term}' -> {dom.domain_name} ({dom.source_ref})")
                    break
        if score > 0.0:
            matched_domains.append(dom.domain_name)
            domain_scores.append(min(1.0, score))
    capability_score = round(min(1.0, max(domain_scores, default=0.0) + max(0, len(matched_domains) - 1) * float(cfg["extra_domain_bonus"])), 3)

    semantic_score, mode = 0.0, "disabled"
    combined = " | ".join(field_texts.get(k, "").strip() for k in ("title", "category", "summary", "attachments") if field_texts.get(k, "").strip())[:int(cfg["semantic_text_chars"])]
    if enable_semantic and combined:
        embedder = Embedder.get(embedding_model)
        if embedder is not None:
            sims = _domain_vectors(profile, embedder, embedding_model) @ embedder.embed_query(combined)
            best, floor, mode = int(np.argmax(sims)), float(cfg["semantic_floor"]), embedding_model
            semantic_score = round(float(min(1.0, max(0.0, sims[best]))), 3)
        else:
            sims = [_lexical_cosine(combined, d.semantic_text) for d in profile.domains]
            best, floor, mode = int(np.argmax(sims)), float(cfg["lexical_floor"]), "lexical_fallback"
            semantic_score = round(min(1.0, sims[best]), 3)
        best_name = profile.domains[best].domain_name
        if semantic_score >= floor and best_name not in matched_domains:
            matched_domains.append(best_name)
            evidence.append(f"semantic({mode}): {semantic_score:.2f} -> {best_name}")

    return capability_score, semantic_score, matched_domains, matched_terms[:15], evidence[:12], mode
