"""Dynamic, Zero-Hardcode Persistent Company Context Compiler (`engines/rag/`).

Extracts executive identity, verified capabilities, active/superseded certifications,
financial capacity, exclusions, and readiness gaps purely from the live indexed corpus
(`chunks.json` + JSON structured profiles) after `PrivacyGuard` sanitization.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional

from engines.rag.core.indexer import compute_kb_signature
from engines.rag.core.privacy import PrivacyGuard
from engines.rag.core.schemas import resolve_rag_paths


def load_company_context_json(root_dir: Path) -> Dict[str, Any]:
    path = resolve_rag_paths(root_dir)["index_dir"] / "company_context.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def load_company_context_markdown(root_dir: Path, max_chars: int = 6000) -> str:
    path = resolve_rag_paths(root_dir)["index_dir"] / "company_context.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace").strip()[:max_chars]


class CompanyContextCompiler:
    """Distills live indexed KB cards into structured `company_context.json` & `.md` cleanly."""

    def __init__(self, root_dir: Path, groq_client: Optional[Any] = None) -> None:
        self.root_dir = Path(root_dir).resolve()
        paths = resolve_rag_paths(self.root_dir)
        self.index_dir = paths["index_dir"]
        self.sot_dir = paths["authoritative_dir"]
        self.manifest_file = self.index_dir / "manifest.json"
        self.overrides_file = self.index_dir / "version_overrides.json"
        self.chunks_file = self.index_dir / "chunks.json"
        self.context_json_file = self.index_dir / "company_context.json"
        self.context_md_file = self.index_dir / "company_context.md"
        self.groq_client = groq_client
        self.privacy = PrivacyGuard(self.root_dir)

    def _manifest_signature(self, manifest: Dict[str, str]) -> str:
        overrides: Dict[str, Any] = {}
        if self.overrides_file.is_file():
            try:
                overrides = json.loads(self.overrides_file.read_text(encoding="utf-8"))
            except Exception:
                overrides = {}
        return compute_kb_signature(manifest, overrides)

    @staticmethod
    def _extract_json_payload(raw_text: str) -> Optional[Dict[str, Any]]:
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw_text)
        candidate = match.group(1).strip() if match else raw_text.strip()
        try:
            data = json.loads(candidate)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    @staticmethod
    def _derive_keyword_patterns(text: str) -> List[str]:
        """Derives lowercase policy matching phrases dynamically from any exclusion line."""
        clean = re.sub(r"\[source:[^\]]+\]", "", text).strip()
        head = re.split(r"[:(\[]", clean, maxsplit=1)[0].strip().lower()
        generic = {
            "not", "held", "does", "supported", "support", "claim", "without", "active",
            "direct", "missing", "authorization", "service", "services", "system", "systems",
            "management", "compliance", "policy", "terms", "exceeding", "mandatory",
            "moderate", "level", "re-hosting", "days", "trigger", "red-flag",
        }
        patterns: List[str] = []
        for sub in re.split(r"[/,;]+", head):
            phrase = sub.strip(" .-*")
            words = [w for w in phrase.split() if w not in generic]
            if words:
                joined = " ".join(words)
                if 4 <= len(joined) <= 60 and joined not in patterns:
                    patterns.append(joined)
        for token in re.findall(r"\b[a-z0-9][a-z0-9.+-]{3,32}\b", head):
            if token not in generic and token not in patterns and len(token) >= 5:
                patterns.append(token)
        return patterns[:5]

    def _load_sanitized_structured_profile(self) -> Dict[str, Any]:
        """Reads any JSON company profile inside `authoritative/` cleanly after PII redaction."""
        if not self.sot_dir.is_dir():
            return {}
        for p in sorted(self.sot_dir.rglob("*.json")):
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and ("corporate_identity" in raw or "capability_matrix_and_oem_ecosystem" in raw):
                    safe, _, _ = self.privacy.sanitize_json_node(raw, inherited_tier="public_proposal_safe")
                    return safe if isinstance(safe, dict) else {}
            except Exception:
                continue
        return {}

    def _compile_deterministic(
        self,
        chunks: List[Dict[str, Any]],
        manifest: Dict[str, str],
        signature: str,
    ) -> Dict[str, Any]:
        safe_chunks, _ = self.privacy.filter_candidates(chunks, consumer_profile="internal_qualification")
        active = [c for c in safe_chunks if str(c.get("lifecycle_status") or "active").lower() != "superseded"]
        ordered = [c for c in active if c.get("is_canonical")] + [c for c in active if not c.get("is_canonical")]
        canonical_files = sorted({str(c["source_file"]) for c in active if c.get("is_canonical")})
        all_files = sorted({str(c["source_file"]) for c in active})

        profile = self._load_sanitized_structured_profile()
        corp = profile.get("corporate_identity") or {}
        company_name = str(corp.get("legal_name") or "").strip()

        sections: List[str] = []
        capabilities: List[str] = []
        certifications: List[str] = []
        exclusions: List[Dict[str, Any]] = []
        commercial_lines: List[str] = []
        case_studies: List[str] = []
        summary_lines: List[str] = []

        if corp:
            inc = corp.get("incorporation_date") or ""
            cuin = corp.get("corporate_universal_identification_no_cuin") or ""
            ntn = (corp.get("tax_identifiers") or {}).get("fbr_ntn") or ""
            wf = (corp.get("workforce_headcount") or {}).get("fy2025_year_end_employees") or ""
            offices = [o.get("city") for o in ((corp.get("offices_and_facilities") or {}).get("active_offices") or []) if o.get("city")]
            parts = [
                f"{company_name} (incorporated {inc})" if inc else company_name,
                f"CUIN {cuin}" if cuin else "",
                f"FBR NTN {ntn}" if ntn else "",
                f"{wf} active employees (FY2025)" if wf else "",
                f"Offices: {', '.join(offices)}" if offices else "",
            ]
            summary_lines.append(". ".join(p for p in parts if p) + ". [source: authoritative/company_master_profile.json]")

        for reg in profile.get("statutory_registrations_and_certifications") or []:
            if not isinstance(reg, dict):
                continue
            r_type = str(reg.get("registration_type") or "").strip()
            r_num = str(reg.get("registration_number") or "").strip()
            status = str(reg.get("status") or "Active").strip()
            tag = " [OLDER PRINT / RENEWAL NOTE]" if reg.get("is_older_version") else ""
            if r_type:
                certifications.append(f"{r_type} ({r_num or status}) — {status}{tag} [source: authoritative/company_master_profile.json]")

        for dom in (profile.get("capability_matrix_and_oem_ecosystem") or {}).get("core_capability_domains") or []:
            if isinstance(dom, dict) and dom.get("domain"):
                subs = ", ".join(str(x) for x in (dom.get("sub_capabilities") or [])[:2])
                capabilities.append(f"{dom['domain']}: {subs} [source: authoritative/company_master_profile.json]")

        for proj in (profile.get("past_performance_portfolio") or [])[:20]:
            if not isinstance(proj, dict) or str(proj.get("sensitivity_tier") or "").startswith("restricted"):
                continue
            pid = proj.get("project_id") or ""
            title = proj.get("project_title") or ""
            client = proj.get("client_name") or ""
            val = proj.get("contract_value") or {}
            amt = f"{val.get('currency', '')} {val.get('amount', '')}".strip()
            if pid and title:
                case_studies.append(f"{pid}: {client} — {title} ({amt}) [source: authoritative/company_master_profile.json]")

        fin_metrics = (profile.get("financial_history") or {}).get("hybrid_financial_metrics") or {}
        if fin_metrics:
            turn2 = fin_metrics.get("two_year_average_net_turnover_fy24_fy25_pkr")
            if isinstance(turn2, dict) or turn2:
                commercial_lines.append(f"2-Year Average Net Turnover (FY24–FY25): {turn2} [source: authoritative/company_master_profile.json]")

        for c in ordered:
            sec = str(c.get("section_path") or "").strip()
            src = str(c.get("source_file") or "")
            txt = str(c.get("text") or "").strip()
            if sec and sec not in sections:
                sections.append(sec)
            for raw_line in txt.splitlines():
                line = raw_line.strip(" \t•-*")
                if not line:
                    continue
                low = line.lower()
                if not corp and any(tok in low for tok in ("founded", "employees", "headcount", "offices", "incorporated")) and len(summary_lines) < 6:
                    summary_lines.append(f"{line} [source: {src}]")
                if not certifications and any(tok in low for tok in ("iso", "certificate", "ntn", "secp", "pseb", "pec")) and len(certifications) < 12:
                    certifications.append(f"{line} [source: {src}]")
                if any(tok in low for tok in ("not held", "not supported", "does not hold", "do not claim", "explicit exclusion")) and len(exclusions) < 12:
                    pats = self._derive_keyword_patterns(line)
                    exclusions.append({
                        "topic": line.split(":", 1)[0][:120],
                        "detail": f"{line} [source: {src}]",
                        "keyword_patterns": pats,
                        "source_file": src,
                    })

        if not company_name:
            company_name = "Verified Company Profile"
            for c in ordered[:5]:
                for ln in str(c.get("text") or "").splitlines():
                    if any(tok in ln.lower() for tok in ("limited", "ltd.", "inc.", "corp", "pvt")) and 6 < len(ln.strip()) < 110:
                        company_name = ln.strip().lstrip("#*- ")
                        break
                if company_name != "Verified Company Profile":
                    break

        red_flag_rules = [
            {"label": ex["topic"], "patterns": ex["keyword_patterns"], "severity": "RED", "source_file": ex["source_file"]}
            for ex in exclusions if ex.get("keyword_patterns")
        ]

        payload: Dict[str, Any] = {
            "manifest_signature": signature,
            "compiled_at": datetime.now(timezone.utc).isoformat(),
            "compilation_mode": "deterministic",
            "model": "deterministic-extractor",
            "company_name": self.privacy.scrub_output(company_name, consumer_profile="internal_qualification"),
            "canonical_files": canonical_files,
            "source_files": all_files,
            "total_chunks": len(chunks),
            "summary": self.privacy.scrub_output(" | ".join(summary_lines[:4]) or "See indexed canonical company documents.", consumer_profile="internal_qualification"),
            "sections_covered": sections[:30],
            "capabilities": capabilities[:12],
            "certifications": certifications[:15],
            "explicit_exclusions": exclusions,
            "commercial_boundaries": {"notes": commercial_lines[:10], "red_flag_rules": red_flag_rules},
            "case_studies": case_studies[:15],
        }
        payload["markdown"] = self.privacy.scrub_output(self._render_markdown(payload), consumer_profile="internal_qualification")
        return payload

    def _compile_with_groq(self, chunks: List[Dict[str, Any]], manifest: Dict[str, str], signature: str) -> Optional[Dict[str, Any]]:
        groq = self.groq_client
        if groq is None:
            from server.llm.groq_client import GroqClient

            groq = GroqClient(root_dir=self.root_dir)
        if not groq.is_configured():
            return None

        safe_chunks, _ = self.privacy.filter_candidates(chunks, consumer_profile="internal_qualification")
        canonical = [c for c in safe_chunks if c.get("is_canonical") and not str(c.get("sensitivity_tier") or "").startswith("restricted")]
        past_kb = [c for c in safe_chunks if not c.get("is_canonical") and not str(c.get("sensitivity_tier") or "").startswith("restricted")]
        canonical_files = sorted({str(c["source_file"]) for c in safe_chunks if c.get("is_canonical")})
        all_files = sorted({str(c["source_file"]) for c in safe_chunks})

        blocks: List[str] = []
        used = 0
        for c in canonical + past_kb:
            if str(c.get("lifecycle_status") or "active").lower() == "superseded" or c.get("is_older_version"):
                continue
            tag = "CURRENT AUTHORITATIVE" if c.get("is_canonical") else "HISTORICAL REF"
            block = f"[{tag}] [source: {c['source_file']}] ({c.get('section_path', '')}, {c.get('page_or_row', '')})\n{c['text']}"
            if used + len(block) > 42000:
                break
            blocks.append(block)
            used += len(block)

        sys_prompt = "You are the Company Knowledge Compiler. Extract ONLY strictly verified, non-PII facts from the provided excerpts. Return valid JSON in ```json fences."
        user_prompt = (
            "Compile a canonical JSON Company Profile from the excerpts below.\n"
            "Rules:\n"
            "- [CURRENT AUTHORITATIVE] always overrides older refs.\n"
            "- Never invent facts, and keep `[REDACTED-...]` placeholders untouched.\n"
            "Schema:\n"
            '{"company_name":"...","summary":"2-4 sentences [source: ...]","headcount_and_hubs":"...","capabilities":["..."],"certifications":["..."],"explicit_exclusions":[{"topic":"...","detail":"...","keyword_patterns":["..."],"source_file":"..."}],"commercial_boundaries":{"minimum_contract_value":"...","payment_terms_limit":"...","liability_and_ld_caps":"...","rate_card_summary":"...","notes":["..."],"red_flag_rules":[]},"case_studies":["..."]}\n\n'
            + "\n\n---\n\n".join(blocks)
        )
        comp = groq.complete(messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}], temperature=0.05, max_tokens=3200, reasoning_effort="medium")
        parsed = self._extract_json_payload(comp.content)
        if not parsed or not parsed.get("company_name"):
            return None

        payload: Dict[str, Any] = {
            "manifest_signature": signature,
            "compiled_at": datetime.now(timezone.utc).isoformat(),
            "compilation_mode": "groq",
            "model": comp.model,
            "token_usage": {"prompt_tokens": comp.prompt_tokens, "completion_tokens": comp.completion_tokens, "total_tokens": comp.total_tokens},
            "canonical_files": canonical_files,
            "source_files": all_files,
            "total_chunks": len(chunks),
            "company_name": self.privacy.scrub_output(str(parsed.get("company_name", "")).strip(), consumer_profile="internal_qualification"),
            "summary": self.privacy.scrub_output(str(parsed.get("summary", "")).strip(), consumer_profile="internal_qualification"),
            "headcount_and_hubs": self.privacy.scrub_output(str(parsed.get("headcount_and_hubs", "")).strip(), consumer_profile="internal_qualification"),
            "capabilities": [self.privacy.scrub_output(str(x), consumer_profile="internal_qualification") for x in (parsed.get("capabilities") or [])],
            "certifications": [self.privacy.scrub_output(str(x), consumer_profile="internal_qualification") for x in (parsed.get("certifications") or [])],
            "explicit_exclusions": list(parsed.get("explicit_exclusions") or []),
            "commercial_boundaries": dict(parsed.get("commercial_boundaries") or {}),
            "case_studies": [self.privacy.scrub_output(str(x), consumer_profile="internal_qualification") for x in (parsed.get("case_studies") or [])],
        }
        payload["markdown"] = self.privacy.scrub_output(self._render_markdown(payload), consumer_profile="internal_qualification")
        return payload

    @staticmethod
    def _render_markdown(payload: Dict[str, Any]) -> str:
        lines: List[str] = [
            f"# Persistent Company Knowledge Profile — {payload.get('company_name', 'Company')}",
            f"_Compiled: {payload.get('compiled_at', '')} | Canonical Sources: {', '.join(payload.get('canonical_files') or []) or 'None'} | Total Indexed Files: {len(payload.get('source_files') or [])}_",
            "",
            "## Executive Profile & Capacity",
            str(payload.get("summary") or "No summary available."),
        ]
        if payload.get("headcount_and_hubs"):
            lines.append(f"\n- **Headcount & Offices:** {payload['headcount_and_hubs']}")
        if payload.get("capabilities"):
            lines.extend(["", "## Core Verified Capabilities"] + [f"- {c}" for c in payload["capabilities"][:12]])
        if payload.get("certifications"):
            lines.extend(["", "## Registrations & Certifications"] + [f"- {c}" for c in payload["certifications"][:15]])
        if payload.get("explicit_exclusions"):
            lines.extend(["", "## Explicit Exclusions & Red-Flag Boundaries"])
            for ex in payload["explicit_exclusions"][:12]:
                lines.append(f"- **{ex.get('topic', 'Exclusion')}:** {ex.get('detail', '')}" if isinstance(ex, dict) else f"- {ex}")
        comm = payload.get("commercial_boundaries") or {}
        if comm:
            lines.extend(["", "## Commercial & Financial Capacity"])
            for key, label in (("minimum_contract_value", "Minimum Contract Value"), ("payment_terms_limit", "Payment Terms"), ("liability_and_ld_caps", "Liability & LD Caps"), ("rate_card_summary", "Indicative Rate Card")):
                if comm.get(key):
                    lines.append(f"- **{label}:** {comm[key]}")
            for note in (comm.get("notes") or [])[:8]:
                lines.append(f"- {note}")
        if payload.get("case_studies"):
            lines.extend(["", "## Reference Contracts & Projects"] + [f"- {cs}" for cs in payload["case_studies"][:12]])
        return "\n".join(lines).strip() + "\n"

    def compile(self, force: bool = False, use_llm: bool = True) -> Dict[str, Any]:
        self.index_dir.mkdir(parents=True, exist_ok=True)
        raw_manifest = json.loads(self.manifest_file.read_text(encoding="utf-8")) if self.manifest_file.is_file() else {}
        manifest = (
            dict(raw_manifest["files"])
            if isinstance(raw_manifest, dict) and isinstance(raw_manifest.get("files"), dict)
            else (raw_manifest if isinstance(raw_manifest, dict) else {})
        )
        chunks = json.loads(self.chunks_file.read_text(encoding="utf-8")) if self.chunks_file.is_file() else []
        signature = self._manifest_signature(manifest)

        if not force and self.context_json_file.is_file() and self.context_md_file.is_file():
            try:
                existing = json.loads(self.context_json_file.read_text(encoding="utf-8"))
                if existing.get("manifest_signature") == signature:
                    return existing
            except Exception:
                pass

        if not chunks:
            empty_payload: Dict[str, Any] = {
                "manifest_signature": signature,
                "compiled_at": datetime.now(timezone.utc).isoformat(),
                "compilation_mode": "empty",
                "model": "none",
                "company_name": "Unconfigured Company Knowledge Base",
                "canonical_files": [],
                "source_files": [],
                "total_chunks": 0,
                "summary": "No company documents indexed yet.",
                "certifications": [],
                "explicit_exclusions": [],
                "commercial_boundaries": {"notes": [], "red_flag_rules": []},
                "case_studies": [],
                "markdown": "# Persistent Company Knowledge Profile\nNo company documents indexed yet.\n",
            }
            self.context_json_file.write_text(json.dumps(empty_payload, indent=2), encoding="utf-8")
            self.context_md_file.write_text(empty_payload["markdown"], encoding="utf-8")
            return empty_payload

        compiled: Optional[Dict[str, Any]] = None
        if use_llm:
            try:
                compiled = self._compile_with_groq(chunks, manifest, signature)
            except Exception:
                compiled = None
        if compiled is None:
            compiled = self._compile_deterministic(chunks, manifest, signature)

        self.context_json_file.write_text(json.dumps(compiled, indent=2, ensure_ascii=False), encoding="utf-8")
        self.context_md_file.write_text(str(compiled["markdown"]), encoding="utf-8")
        return compiled


def record_verified_capabilities_to_kb(
    root_dir: Path | str,
    entries: List[Dict[str, Any]],
    *,
    rfp_id: str,
) -> Dict[str, Any]:
    """Appends human-confirmed gap resolutions & proofs into authoritative Company Profile + KB and syncs RAG."""
    base = Path(root_dir).resolve()
    clean_entries = [
        e for e in (entries or [])
        if isinstance(e, dict) and str(e.get("response_text") or "").strip()
    ]
    if not clean_entries:
        return {"added_count": 0, "kb_synced": False}

    paths = resolve_rag_paths(base)
    auth_dir = paths["authoritative_dir"]
    auth_dir.mkdir(parents=True, exist_ok=True)
    cap_md_path = auth_dir / "bid_team_verified_capabilities.md"
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    existing_md = cap_md_path.read_text(encoding="utf-8") if cap_md_path.is_file() else (
        "# Bid Team Verified Capabilities & Proofs\n\n"
        "> Canonical capability confirmations & proofs verified during Gate 1 RFP reviews.\n\n"
    )
    existing_low = existing_md.lower()

    new_blocks: List[str] = []
    json_additions: List[Dict[str, Any]] = []
    for entry in clean_entries:
        req_id = str(entry.get("req_id") or "GENERAL").strip()
        req_txt = str(entry.get("requirement_text") or "").strip()
        resp_txt = str(entry.get("response_text") or "").strip()
        proof_fn = str(entry.get("proof_filename") or "").strip()
        sig_probe = resp_txt[:140].lower()
        if sig_probe and sig_probe in existing_low:
            continue
        existing_low += "\n" + sig_probe
        lines = [
            f"## Verified Entry — {req_id} ({stamp})",
            f"- **Source Opportunity:** `{rfp_id}`",
        ]
        if req_txt:
            lines.append(f"- **Requirement Addressed:** {req_txt[:300]}")
        lines.append(f"- **Confirmed Capability / Proof:** {resp_txt}")
        if proof_fn:
            lines.append(f"- **Supporting Proof Artifact:** `{proof_fn}`")
        new_blocks.append("\n".join(lines) + "\n")
        json_additions.append({
            "req_id": req_id,
            "source_rfp_id": rfp_id,
            "requirement_text": req_txt[:300],
            "verified_capability": resp_txt,
            "proof_filename": proof_fn or None,
            "recorded_at": stamp,
        })

    if not new_blocks:
        return {"added_count": 0, "kb_synced": False}

    updated_md = existing_md.rstrip() + "\n\n" + "\n".join(new_blocks)
    cap_md_path.write_text(updated_md, encoding="utf-8")

    # Enrich company_master_profile.json non-destructively when present
    profile_json_path = auth_dir / "company_master_profile.json"
    if profile_json_path.is_file():
        try:
            prof = json.loads(profile_json_path.read_text(encoding="utf-8"))
            if isinstance(prof, dict):
                cur_list = list(prof.get("bid_team_verified_additions") or [])
                seen_caps = {str(x.get("verified_capability") or "").strip().lower() for x in cur_list if isinstance(x, dict)}
                for item in json_additions:
                    if item["verified_capability"].strip().lower() not in seen_caps:
                        cur_list.append(item)
                prof["bid_team_verified_additions"] = cur_list
                tmp_prof = profile_json_path.with_suffix(".json.tmp")
                tmp_prof.write_text(json.dumps(prof, indent=2, ensure_ascii=False), encoding="utf-8")
                tmp_prof.replace(profile_json_path)
        except Exception:
            pass

    kb_synced = False
    try:
        from engines.rag.core.indexer import run_sync_pipeline
        run_sync_pipeline(base, force=False)
        kb_synced = True
    except Exception:
        kb_synced = False

    return {
        "added_count": len(new_blocks),
        "kb_synced": kb_synced,
        "authoritative_file": "authoritative/bid_team_verified_capabilities.md",
    }
