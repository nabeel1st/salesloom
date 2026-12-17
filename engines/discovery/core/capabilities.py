"""Structured Company Capability Representation for Phase 2 L1 Discovery Relevance.

Builds an evidence-traceable profile strictly from verified authoritative files
(`engines/rag/data/authoritative/company_master_profile.json`) without fabricating capabilities,
and reuses the RAG subsystem's cached `BAAI/bge-small-en-v1.5` embedder for semantic similarity.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from engines.rag.core.indexer import get_cached_embedder

_PROFILE_CACHE: Dict[str, Tuple[float, "StructuredCompanyProfile"]] = {}
_PROFILE_LOCK = threading.Lock()
_VECTOR_CACHE: Dict[str, List[Tuple[str, str, List[float]]]] = {}
_VECTOR_LOCK = threading.Lock()

# Concise domain-normalized technical & OEM terms extracted per capability domain (kept traceable to JSON)
_TOKEN_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.+#/-]{1,}")
_STOP_TOKENS = {
    "and", "for", "with", "the", "from", "into", "all", "per", "based", "using", "via",
    "core", "enterprise", "services", "service", "support", "management", "solutions",
    "systems", "system", "platform", "platforms", "projects", "development", "supply",
    "installation", "large", "scale", "24", "7", "100", "2026", "mo", "hr", "hrs",
}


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
    verified_certifications: Tuple[str, ...]
    supplementary_gaps: Tuple[str, ...]
    oem_terms: Tuple[str, ...]
    restricted_domains_note: str
    source_path: str
    signature: str


def _clean_oem_token(raw: str) -> List[str]:
    """Extracts crisp brand/stack match phrases such as `cisco`, `dell emc`, `sd-wan`, `.net core`."""
    cleaned = re.sub(r"\([^)]*\)", " ", raw or "")
    parts = [p.strip() for p in re.split(r"[,;/|]", cleaned) if p.strip()]
    out: List[str] = []
    for part in parts:
        tok = re.sub(r"\s+", " ", part).strip()
        if len(tok) >= 2 and tok.lower() not in _STOP_TOKENS:
            out.append(tok)
    # Also include specific parenthetical product families without numeric noise
    for inside in re.findall(r"\(([^)]+)\)", raw or ""):
        for sub in re.split(r"[,;/]", inside):
            s = sub.strip()
            if len(s) >= 3 and any(c.isalpha() for c in s) and s.lower() not in _STOP_TOKENS:
                out.append(s)
    return out


def _extract_domain_terms(domain_name: str, subs: Sequence[str], oems: Sequence[str]) -> Tuple[str, ...]:
    terms: List[str] = []
    seen: Set[str] = set()

    def _add(val: str) -> None:
        v = re.sub(r"\s+", " ", (val or "")).strip()
        kl = v.lower()
        if len(v) < 2 or kl in seen or kl in _STOP_TOKENS:
            return
        seen.add(kl)
        terms.append(v)

    for oem in oems:
        for tok in _clean_oem_token(str(oem)):
            _add(tok)

    # Extract high-signal domain phrases directly from verified domain name & sub-capabilities
    text_blob = f"{domain_name} | " + " | ".join(subs)
    curated_patterns = (
        "mobile banking", "internet banking", "digital banking", "payment", "raast", "1link",
        "qr payment", "nfc", "biller aggregation", "fintech", "core banking",
        "data center", "disaster recovery", "high-performance computing", "hpc",
        "nvme", "all-flash", "storage array", "sd-wan", "software-defined networking",
        "firewall", "ngfw", "identity services", "dns security", "observability",
        "e-challan", "driving license", "gis", "smart card", "rfid", "digitization",
        "nadra", "smart policing", "contact center", "call center", "itsm",
        "staff augmentation", "workforce outsourcing", "workstation", "endpoint",
        "laptop", "desktop", "printer", "cctv", "surveillance", "switch", "router", "server",
    )
    low = text_blob.lower()
    for pat in curated_patterns:
        if pat in low:
            _add(pat)
    return tuple(terms)


def load_structured_company_profile(root_dir: Optional[Path | str] = None) -> Optional[StructuredCompanyProfile]:
    """Loads and caches `StructuredCompanyProfile` from `company_master_profile.json`."""
    base = Path(root_dir).resolve() if root_dir is not None else Path(__file__).resolve().parents[3]
    profile_path = base / "engines" / "rag" / "data" / "authoritative" / "company_master_profile.json"
    if not profile_path.is_file():
        return None

    mtime = profile_path.stat().st_mtime
    cache_key = str(profile_path)
    with _PROFILE_LOCK:
        cached = _PROFILE_CACHE.get(cache_key)
        if cached is not None and cached[0] == mtime:
            return cached[1]

    try:
        raw = json.loads(profile_path.read_text(encoding="utf-8"))
    except Exception:
        return None

    corp = raw.get("corporate_identity") or {}
    legal_name = str(corp.get("legal_name") or "Company")
    matrix = raw.get("capability_matrix_and_oem_ecosystem") or {}
    domains: List[CapabilityDomainEntry] = []
    all_oems: List[str] = []
    oem_seen: Set[str] = set()

    for idx, item in enumerate(matrix.get("core_capability_domains") or [], start=1):
        if not isinstance(item, dict) or not item.get("domain"):
            continue
        d_name = str(item["domain"]).strip()
        subs = tuple(str(s).strip() for s in (item.get("sub_capabilities") or []) if str(s).strip())
        oems = tuple(str(o).strip() for o in (item.get("verified_oem_and_tech_stack") or []) if str(o).strip())
        mterms = _extract_domain_terms(d_name, subs, oems)
        for oem in oems:
            for tok in _clean_oem_token(oem):
                if tok.lower() not in oem_seen:
                    oem_seen.add(tok.lower())
                    all_oems.append(tok)
        sem_text = f"{d_name}. Capabilities: {'; '.join(subs)}. Stack & OEMs: {', '.join(oems)}."
        domains.append(
            CapabilityDomainEntry(
                domain_id=f"cap-domain-{idx:02d}",
                domain_name=d_name,
                sub_capabilities=subs,
                verified_oems_and_tech=oems,
                match_terms=mterms,
                semantic_text=sem_text,
                source_ref=f"authoritative/company_master_profile.json#core_capability_domains[{idx - 1}]",
            )
        )

    certs: List[str] = []
    for st in raw.get("statutory_registrations_and_certifications") or []:
        if isinstance(st, dict) and st.get("registration_type"):
            status_note = " (older version)" if st.get("is_older_version") else ""
            certs.append(f"{st['registration_type']}{status_note}")

    gaps: List[str] = []
    chk = raw.get("rfp_readiness_supplementary_data_checklist") or {}
    for grp in chk.get("items_to_enrich_when_available") or []:
        if isinstance(grp, dict):
            for fld in grp.get("fields") or []:
                clean_fld = str(fld).strip()
                if clean_fld:
                    gaps.append(clean_fld)

    sig = f"{mtime}:{len(domains)}:{len(all_oems)}"
    profile = StructuredCompanyProfile(
        legal_name=legal_name,
        domains=tuple(domains),
        verified_certifications=tuple(certs),
        supplementary_gaps=tuple(gaps),
        oem_terms=tuple(all_oems),
        restricted_domains_note="restricted_defense capabilities anonymized in external outputs; technical scope preserved.",
        source_path=str(profile_path),
        signature=sig,
    )
    with _PROFILE_LOCK:
        _PROFILE_CACHE[cache_key] = (mtime, profile)
    return profile


def _normalize_vec(vec: Sequence[float]) -> List[float]:
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    if norm <= 1e-12:
        return [0.0 for _ in vec]
    return [float(x) / norm for x in vec]


def _get_offline_bge_embedder(model_name: str = "BAAI/bge-small-en-v1.5") -> Optional[Any]:
    """Loads cached BGE FastEmbed instance strictly offline so L1 filtering never stalls on network."""
    prev = os.environ.get("HF_HUB_OFFLINE")
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        return get_cached_embedder(model_name)
    finally:
        if prev is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = prev


def _domain_vectors(profile: StructuredCompanyProfile, model_name: str) -> Optional[List[Tuple[str, str, List[float]]]]:
    if not profile.domains:
        return None
    vkey = f"{profile.signature}|{model_name}"
    with _VECTOR_LOCK:
        cached = _VECTOR_CACHE.get(vkey)
        if cached is not None:
            return cached
    embedder = _get_offline_bge_embedder(model_name)
    if embedder is None:
        return None
    try:
        texts = [d.semantic_text for d in profile.domains]
        vecs = [_normalize_vec(v.tolist() if hasattr(v, "tolist") else list(v)) for v in embedder.embed(texts)]
        built = [(d.domain_id, d.domain_name, vec) for d, vec in zip(profile.domains, vecs)]
        with _VECTOR_LOCK:
            _VECTOR_CACHE[vkey] = built
        return built
    except Exception:
        return None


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
    embedding_model: str = "BAAI/bge-small-en-v1.5",
) -> Tuple[float, float, List[str], List[str], List[str], str]:
    """Computes capability fit, semantic similarity (BGE offline-first), matched domains/OEMs, and evidence."""
    if profile is None or not profile.domains:
        return 0.0, 0.0, [], [], [], "none"

    matched_domains: List[str] = []
    matched_oems_or_tech: List[str] = []
    evidence: List[str] = []
    oem_seen: Set[str] = set()
    field_weights = {"title": 1.0, "category": 0.85, "attachments": 0.8, "summary": 0.7, "organization": 0.3}

    domain_hit_weights: List[float] = []
    for dom in profile.domains:
        dom_score = 0.0
        for term in dom.match_terms:
            pat = rf"(?<!\w){re.escape(term)}(?!\w)"
            for fname, ftxt in field_texts.items():
                if not ftxt:
                    continue
                if fname == "organization" and len(term) <= 3:
                    continue
                if re.search(pat, ftxt, re.I):
                    dom_score += field_weights.get(fname, 0.5) * (0.28 if len(term) >= 4 else 0.18)
                    if term.lower() not in oem_seen:
                        oem_seen.add(term.lower())
                        matched_oems_or_tech.append(term)
                    evidence.append(f"{fname}: '{term}' -> {dom.domain_name} ({dom.source_ref})")
                    break
        if dom_score > 0.0:
            matched_domains.append(dom.domain_name)
            domain_hit_weights.append(min(1.0, dom_score))

    capability_score = round(min(1.0, max(domain_hit_weights, default=0.0) + max(0, len(matched_domains) - 1) * 0.12), 3)

    semantic_score = 0.0
    sem_mode = "disabled"
    if enable_semantic:
        combined_text = " | ".join(
            part
            for key in ("title", "category", "summary", "attachments")
            for part in ([field_texts.get(key, "").strip()] if field_texts.get(key, "").strip() else [])
        )[:900]
        if combined_text:
            dom_vecs = _domain_vectors(profile, embedding_model)
            embedder = _get_offline_bge_embedder(embedding_model) if dom_vecs else None
            if dom_vecs and embedder is not None:
                try:
                    q_vec = _normalize_vec(
                        next(iter(embedder.embed([combined_text]))).tolist()
                    )
                    best_sim = 0.0
                    best_dom = ""
                    for _, d_name, d_vec in dom_vecs:
                        sim = max(0.0, sum(a * b for a, b in zip(q_vec, d_vec)))
                        if sim > best_sim:
                            best_sim = sim
                            best_dom = d_name
                    semantic_score = round(min(1.0, best_sim), 3)
                    sem_mode = embedding_model
                    if best_dom and semantic_score >= 0.55 and best_dom not in matched_domains:
                        matched_domains.append(best_dom)
                        evidence.append(f"semantic({embedding_model}): {semantic_score:.2f} -> {best_dom}")
                except Exception:
                    embedder = None
            if sem_mode == "disabled":
                # Clean lexical cosine fallback when local BGE weights are absent in environment
                best_lex = 0.0
                best_dom = ""
                for dom in profile.domains:
                    sim = _lexical_cosine(combined_text, dom.semantic_text)
                    if sim > best_lex:
                        best_lex = sim
                        best_dom = dom.domain_name
                semantic_score = round(min(1.0, best_lex), 3)
                sem_mode = "lexical_fallback"
                if best_dom and semantic_score >= 0.35 and best_dom not in matched_domains:
                    matched_domains.append(best_dom)
                    evidence.append(f"semantic(lexical): {semantic_score:.2f} -> {best_dom}")

    return capability_score, semantic_score, matched_domains, matched_oems_or_tech[:15], evidence[:12], sem_mode
