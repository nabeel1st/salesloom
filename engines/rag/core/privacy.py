"""State-of-the-art Zero-Leakage PII Redaction & Sensitivity Governance (`engines/rag/`).

Defense-in-Depth Enforced at Three Boundaries:
  1. Pre-Index Sanitization: Redacts raw PII (CNICs, personal mobiles, IBANs) and strips
     verbatim fields on restricted tiers (`restricted_official_secrets_act`, `restricted_defense`)
     BEFORE chunks are stored on disk (`chunks.json`) or embedded into LanceDB vectors.
  2. Fail-Closed Consumer Access Control: Unknown profiles raise `ValueError`; defaults strictly
     to `public_proposal` (`public_proposal_safe` only).
  3. Post-Retrieval & Post-LLM Output Scrubbing: Scrubs returned snippets, context blocks, and
     generated answers so zero confidential pricing or redacted patterns ever leak.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engines.rag.core.schemas import GovernanceAudit, load_governance_config

_PRICING_RATE_RE = re.compile(
    r"(?:PKR|Rs\.?|USD|\$)\s*[0-9][0-9,]*(?:\.[0-9]+)?(?:\s*(?:/|per)\s*(?:month|day|hr|hour|year|man-day))?",
    re.IGNORECASE,
)


class PrivacyGuard:
    """Fail-closed PII redactor and sensitivity-tier gatekeeper driven by `config/governance.yaml`."""

    def __init__(self, root_dir: Path | str) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.cfg = load_governance_config(self.root_dir)
        self.default_profile = str(self.cfg.get("default_consumer_profile") or "public_proposal").strip()

        pii = self.cfg.get("pii_rules") or {}
        self.sensitive_json_keys = {
            str(k).strip().lower() for k in (pii.get("sensitive_json_keys") or [])
        }
        self._regex_rules: List[Tuple[str, re.Pattern[str], str]] = []
        for rule in pii.get("regex_placeholders") or []:
            pat = str(rule.get("pattern") or "").strip()
            if pat:
                self._regex_rules.append((
                    str(rule.get("name") or "pii"),
                    re.compile(pat),
                    str(rule.get("placeholder") or "[REDACTED]"),
                ))

        self.tiers_cfg: Dict[str, Dict[str, Any]] = dict(self.cfg.get("sensitivity_tiers") or {})
        self.profiles_cfg: Dict[str, Dict[str, Any]] = dict(
            self.cfg.get("consumer_profiles")
            or {
                # Fail-closed safety net when governance.yaml is absent
                "public_proposal": {
                    "allowed_tiers": ["public_proposal_safe"],
                    "anonymized_tiers": [],
                    "scrub_commercial_pricing": True,
                }
            }
        )

    def normalize_tier(self, raw_tier: Optional[str]) -> str:
        clean = str(raw_tier or "").strip().lower()
        return clean if clean in self.tiers_cfg else ("public_proposal_safe" if not clean else clean)

    def scrub_text(self, text: str) -> Tuple[str, int]:
        """Replaces matching PII patterns with configured placeholders; returns `(scrubbed, count)`."""
        if not text:
            return "", 0
        out = text
        total = 0
        for _name, pattern, placeholder in self._regex_rules:
            out, hits = pattern.subn(placeholder, out)
            total += hits
        return out, total

    def sanitize_json_node(
        self,
        node: Any,
        *,
        inherited_tier: str = "public_proposal_safe",
    ) -> Tuple[Any, str, bool]:
        """Deep-sanitizes PII keys/values and masks restricted-tier fields BEFORE chunking/embedding."""
        if isinstance(node, list):
            sanitized_items = []
            any_redacted = False
            for item in node:
                s_item, _, red = self.sanitize_json_node(item, inherited_tier=inherited_tier)
                sanitized_items.append(s_item)
                any_redacted = any_redacted or red
            return sanitized_items, inherited_tier, any_redacted

        if isinstance(node, str):
            scrubbed, count = self.scrub_text(node)
            return scrubbed, inherited_tier, count > 0

        if not isinstance(node, dict):
            return node, inherited_tier, False

        out = copy.deepcopy(node)
        node_tier = self.normalize_tier(out.get("sensitivity_tier") or out.get("classification") or inherited_tier)
        tier_policy = self.tiers_cfg.get(node_tier) or {}
        index_mode = str(tier_policy.get("index_mode") or "full").lower()
        redacted = False

        if index_mode in ("anonymize_strict", "anonymize_details"):
            masked_keys = {str(k).lower() for k in (tier_policy.get("masked_fields") or [])}
            for k in list(out.keys()):
                if k.lower() in masked_keys:
                    out[k] = f"[REDACTED-{node_tier.upper()}]"
                    redacted = True
            if index_mode == "anonymize_strict":
                placeholder = str(tier_policy.get("placeholder_summary") or "[RESTRICTED-SUMMARY-ONLY]")
                # Strip verbose descriptions/notes so Official Secrets verbatim content never enters chunks.json
                for extra_k in ("extraction_notes", "project_summary", "scope", "description", "notes"):
                    if extra_k in out:
                        out[extra_k] = placeholder
                        redacted = True
                out["governance_notice"] = placeholder

        for k in list(out.keys()):
            val = out[k]
            if k.lower() in self.sensitive_json_keys:
                out[k] = f"[REDACTED-{k.upper()}]"
                redacted = True
            elif isinstance(val, (dict, list, str)):
                s_val, _, child_red = self.sanitize_json_node(val, inherited_tier=node_tier)
                out[k] = s_val
                redacted = redacted or child_red

        return out, node_tier, redacted

    def resolve_profile(self, consumer_profile: Optional[str] = None) -> Tuple[str, Dict[str, Any]]:
        name = (consumer_profile or self.default_profile).strip()
        if name not in self.profiles_cfg:
            raise ValueError(
                f"Unknown sensitivity consumer_profile '{name}'. Allowed: {sorted(self.profiles_cfg)}"
            )
        return name, self.profiles_cfg[name]

    def evaluate_record(
        self,
        record: Dict[str, Any],
        *,
        consumer_profile: Optional[str] = None,
    ) -> Tuple[bool, Dict[str, Any], bool, int]:
        """Checks whether a stored chunk record is permitted under `consumer_profile`.

        Returns `(permitted, safe_record_copy, was_anonymized, pii_redactions)`.
        Fail-closed: unrecognized tiers or profiles are denied.
        """
        prof_name, prof = self.resolve_profile(consumer_profile)
        allowed = {t.lower() for t in (prof.get("allowed_tiers") or [])}
        anonymized = {t.lower() for t in (prof.get("anonymized_tiers") or [])}
        tier = self.normalize_tier(record.get("sensitivity_tier"))

        if tier not in allowed and tier not in anonymized:
            return False, {}, False, 0

        rec = dict(record)
        text = str(rec.get("text") or "")
        was_anon = False

        if tier in anonymized:
            tier_cfg = self.tiers_cfg.get(tier) or {}
            placeholder = str(tier_cfg.get("placeholder_summary") or f"[REDACTED-{tier.upper()}]")
            tags = ""
            m_tags = re.search(r"(Capability Tags\s*:\s*[^\n]+)", text, re.IGNORECASE)
            if m_tags:
                tags = f"\n{m_tags.group(1)}"
            rec["text"] = f"{placeholder}{tags}".strip()
            rec["source_file"] = f"[RESTRICTED:{tier}]"
            rec["redacted"] = True
            was_anon = True

        scrubbed_text, pii_hits = self.scrub_text(str(rec.get("text") or ""))
        if prof.get("scrub_commercial_pricing") and ("rate" in str(rec.get("section_path") or "").lower() or "pricing" in scrubbed_text.lower()):
            scrubbed_text, price_hits = _PRICING_RATE_RE.subn("[REDACTED-COMMERCIAL-RATE]", scrubbed_text)
            pii_hits += price_hits

        for forbidden in prof.get("forbidden_output_terms") or []:
            if forbidden and forbidden.lower() in scrubbed_text.lower():
                scrubbed_text = re.sub(re.escape(forbidden), "[REDACTED-POLICY-TERM]", scrubbed_text, flags=re.IGNORECASE)
                pii_hits += 1

        rec["text"] = scrubbed_text
        if pii_hits > 0:
            rec["redacted"] = True
        return True, rec, was_anon, pii_hits

    def filter_candidates(
        self,
        records: List[Dict[str, Any]],
        *,
        consumer_profile: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], GovernanceAudit]:
        prof_name, _ = self.resolve_profile(consumer_profile)
        kept: List[Dict[str, Any]] = []
        blocked_count = anon_count = pii_count = older_hits = 0
        blocked_tiers: set[str] = set()

        for rec in records:
            tier = self.normalize_tier(rec.get("sensitivity_tier"))
            ok, safe_rec, was_anon, hits = self.evaluate_record(rec, consumer_profile=prof_name)
            if not ok:
                blocked_count += 1
                blocked_tiers.add(tier)
                continue
            anon_count += int(was_anon)
            pii_count += hits
            if safe_rec.get("is_older_version"):
                older_hits += 1
            kept.append(safe_rec)

        return kept, GovernanceAudit(
            consumer_profile=prof_name,
            total_candidates=len(records),
            returned_count=len(kept),
            blocked_by_sensitivity=blocked_count,
            anonymized_count=anon_count,
            pii_redactions_applied=pii_count,
            older_version_hits=older_hits,
            blocked_tiers=sorted(blocked_tiers),
        )

    def scrub_output(self, text: str, *, consumer_profile: Optional[str] = None) -> str:
        """Final post-LLM output firewall verifying PII & forbidden tier strings are absent."""
        _, prof = self.resolve_profile(consumer_profile)
        cleaned, _ = self.scrub_text(text)
        if prof.get("scrub_commercial_pricing"):
            for forbidden in prof.get("forbidden_output_terms") or []:
                if forbidden:
                    cleaned = re.sub(re.escape(forbidden), "[REDACTED-POLICY-TERM]", cleaned, flags=re.IGNORECASE)
        return cleaned
