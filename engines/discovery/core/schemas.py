"""Clear Pydantic v2 domain models for procurement discovery, two-level filtering, and archiving."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class AuthMode(str, Enum):
    PUBLIC = "public"
    OPTIONAL_DOWNLOAD_LOGIN = "optional_download_login"
    CREDENTIALS = "credentials"


class SourceFetchStatus(str, Enum):
    OK = "ok"
    NO_ACTIVE = "no_active"
    AUTH_REQUIRED = "auth_required"
    BLOCKED = "blocked"
    FETCH_FAILED = "fetch_failed"


class DomainFilterStatus(str, Enum):
    PENDING = "PENDING"
    CANDIDATE_IN_DOMAIN = "CANDIDATE_IN_DOMAIN"
    NEEDS_MANUAL_DOMAIN_REVIEW = "NEEDS_MANUAL_DOMAIN_REVIEW"
    IGNORED_OUT_OF_DOMAIN = "IGNORED_OUT_OF_DOMAIN"


class TenderLifecycleStatus(str, Enum):
    DISCOVERED = "DISCOVERED"
    L1_PASSED = "L1_PASSED"
    DOWNLOADED = "DOWNLOADED"
    CORRIGENDUM_DETECTED = "CORRIGENDUM_DETECTED"
    PROMOTED = "PROMOTED"
    IGNORED = "IGNORED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    BLOCKED = "BLOCKED"


class PortalSource(BaseModel):
    """Configured procurement portal entry (public or authenticated)."""

    portal_id: str
    label: str
    province: str = "Federal"
    source_url: str
    fetch_method: str = "playwright"  # playwright | httpx
    auth_mode: AuthMode = AuthMode.PUBLIC
    enabled: bool = True
    preserve_previous_on_failure: bool = True
    allowed_domains: List[str] = Field(default_factory=list)
    credential_ref: Optional[str] = None
    portal_category: str = "public"  # public | private
    max_pages: Optional[int] = Field(default=None, ge=1, le=50)
    health_flag: str = ""  # "" | flagged | waf_blocked | auth_required


class PortalSourceCatalog(BaseModel):
    """Schema validating `engines/discovery/config/sources.yaml` for dynamic site add/remove."""

    schema_version: int = 1
    sources: List[PortalSource] = Field(default_factory=list)


class DomainKeywordLists(BaseModel):
    include: List[str] = Field(default_factory=lambda: [
        "software", "web", "portal", "mobile app", "application", "cloud", "ai",
        "artificial intelligence", "data", "analytics", "cyber", "security", "erp",
        "crm", "it", "ict", "digital", "automation", "devops", "database", "api",
    ])
    exclude: List[str] = Field(default_factory=lambda: [
        "civil work", "construction", "building", "road", "furniture", "stationery",
        "medicines", "pharmaceutical", "surgical", "janitorial", "catering", "fuel",
        "lubricant", "vehicle", "security guard", "uniform",
    ])
    ambiguous_review: List[str] = Field(default_factory=lambda: [
        "hardware and software", "smart", "turnkey", "consultancy",
    ])
    hard_notice_exclude: List[str] = Field(default_factory=lambda: [
        "cancellation", "cancellation of tender", "evaluation report",
        "award of contract", "corrigendum cancelled", "blacklisted",
    ])
    physical_scope_terms: List[str] = Field(default_factory=lambda: [
        "furniture", "renovation", "civil work", "construction", "building", "road",
    ])
    concrete_tech_terms: List[str] = Field(default_factory=lambda: [
        "software", "server", "switch", "router", "firewall", "hpc", "storage",
        "cloud", "network", "database", "application", "portal", "api", "ict",
        "mobile banking", "raast", "laptop", "sd-wan",
    ])


class SecurityMarkerLists(BaseModel):
    auth_gates: List[str] = Field(default_factory=lambda: [
        "verify you are human", "g-recaptcha", "hcaptcha", "cf-turnstile",
        "please log in", "login required", "sign in to download",
    ])
    waf_blocks: List[str] = Field(default_factory=lambda: [
        "403 forbidden", "access denied", "attention required! | cloudflare",
        "_incapsula_resource", "incapsula incident", "swudnsai", "enable javascript and cookies",
    ])


class ExtractorDictionaryLists(BaseModel):
    downloadable_extensions: List[str] = Field(default_factory=lambda: [
        ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".zip", ".csv", ".txt",
    ])
    nav_skip_labels: List[str] = Field(default_factory=lambda: [
        "home", "about", "about us", "contact", "contact us", "login", "sign in",
        "register", "privacy policy", "terms", "sitemap", "downloads", "read more",
        "view all", "back", "next", "previous",
    ])
    generic_anchor_labels: List[str] = Field(default_factory=lambda: [
        "view", "detail", "details", "more", "see more",
        "tender notice", "bidding document", "download", "open",
    ])
    non_tender_status_labels: List[str] = Field(default_factory=lambda: [
        "published", "open", "closed", "work", "goods", "services", "consultancy",
    ])


class DiscoveryDictionaries(BaseModel):
    """Schema backing `engines/discovery/config/dictionaries.yaml`."""

    domain_keywords: DomainKeywordLists = Field(default_factory=DomainKeywordLists)
    security_markers: SecurityMarkerLists = Field(default_factory=SecurityMarkerLists)
    extractor_dictionaries: ExtractorDictionaryLists = Field(default_factory=ExtractorDictionaryLists)


class ScrapedListing(BaseModel):
    """Lightweight tender row captured during Hop-1 listing crawl before downloading files."""

    portal_id: str
    tender_ref: str = ""
    title: str
    organization: str = ""
    category: str = ""
    published_date: Optional[str] = None
    deadline: Optional[str] = None
    date_confidence: str = "extracted"  # extracted | inferred | ambiguous | missing
    date_source: str = ""
    summary: str = ""
    detail_url: str
    attachment_urls: List[str] = Field(default_factory=list)
    scraped_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class AttachmentVersion(BaseModel):
    """Immutable versioned download entry stored under tender archive `files/`."""

    version: int = Field(ge=1)
    filename: str
    relative_path: str
    source_url: str
    sha256: str
    size_bytes: int = Field(ge=0)
    downloaded_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class ExclusionFinding(BaseModel):
    """Structured explanation of a matched negative/exclusion rule during L1 evaluation."""

    rule: str
    matched_text: str
    matched_field: str = "title"
    definitive: bool = True
    reason: str = ""


class RelevanceSignalBreakdown(BaseModel):
    """Explainable multi-signal scoring provenance for Level 1 relevance decisions."""

    keyword_score: float = Field(default=0.0, ge=0.0, le=1.0)
    semantic_score: float = Field(default=0.0, ge=0.0, le=1.0)
    capability_score: float = Field(default=0.0, ge=0.0, le=1.0)
    context_score: float = Field(default=0.0, ge=0.0, le=1.0)
    date_status: str = "valid"  # valid | expired | stale_undated | ambiguous | missing
    confidence_level: str = "low"  # high | medium | low
    matched_fields: List[str] = Field(default_factory=list)
    matched_capabilities: List[str] = Field(default_factory=list)
    matched_oems_or_tech: List[str] = Field(default_factory=list)
    supporting_evidence: List[str] = Field(default_factory=list)
    thresholds_provisional: bool = True


class DomainFilterVerdict(BaseModel):
    """Level 1 multi-signal domain & capability classification outcome."""

    status: DomainFilterStatus
    score_hint: float = Field(default=0.0, ge=0.0, le=1.0)
    matched_include_terms: List[str] = Field(default_factory=list)
    matched_exclude_terms: List[str] = Field(default_factory=list)
    reason: str
    signal_breakdown: Optional[RelevanceSignalBreakdown] = None
    exclusion_findings: List[ExclusionFinding] = Field(default_factory=list)
    evaluated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class TenderArchiveRecord(BaseModel):
    """Self-describing persistent snapshot written as `tender_record.json` inside `engines/discovery/data/portals/.../`."""

    dedup_key: str
    portal_id: str
    tender_ref: str = ""
    title: str
    organization: str = ""
    category: str = ""
    published_date: Optional[str] = None
    deadline: Optional[str] = None
    detail_url: str
    lifecycle_status: TenderLifecycleStatus = TenderLifecycleStatus.DISCOVERED
    domain_verdict: Optional[DomainFilterVerdict] = None
    attachments: List[AttachmentVersion] = Field(default_factory=list)
    corrigenda_history: List[Dict[str, str]] = Field(default_factory=list)
    promoted_rfp_id: Optional[str] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @field_validator("lifecycle_status", mode="before")
    @classmethod
    def _coerce_legacy_lifecycle(cls, val: Any) -> Any:
        if isinstance(val, str) and val.strip().upper() == "L2_SCORED":
            return TenderLifecycleStatus.L1_PASSED.value
        return val


class CrawlJobRun(BaseModel):
    """Audit record of a single portal crawl execution."""

    run_id: str
    portal_id: str
    status: SourceFetchStatus
    fetch_method_used: str = "playwright"
    listings_found: int = 0
    in_domain_count: int = 0
    ignored_count: int = 0
    attachments_downloaded: int = 0
    error_message: str = ""
    started_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    finished_at: Optional[str] = None


class PortalRecipe(BaseModel):
    """Adaptive CSS/DOM recipe learned by Agent 0 for deterministic 0-token repeat runs."""

    portal_id: str
    listing_url: str
    row_selector: str = "tr"
    link_selector: str = "a[href]"
    link_column: Optional[int] = None
    title_column: Optional[int] = None
    date_columns: List[int] = Field(default_factory=list)
    organization_column: Optional[int] = None
    next_page_selector: Optional[str] = None
    detail_attachment_selector: Optional[str] = None
    search_input_selector: Optional[str] = None
    notes: str = ""
    version: int = Field(default=1, ge=1)
    status: str = "approved"  # approved | draft | rejected
    success_count: int = Field(default=1, ge=0)
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class SearchResultItem(BaseModel):
    """Normalized, SSRF-validated web search discovery hit wrapped for Agent 0."""

    title: str
    url: str
    domain: str
    snippet: str = ""
    is_direct_document: bool = False


class FetchResult(BaseModel):
    """Standardized output contract returned by every pluggable PageFetcher provider."""

    html: str = ""
    status_code: int = 0
    final_url: str = ""
    provider_name: str = "playwright"


class AgentScoutRunResult(BaseModel):
    """Structured telemetry & output from running Agent 0 (`rfp-discovery-scout`)."""

    portal_id: Optional[str] = None
    mode: str  # recipe | groq-direct | openclaw | dry-run
    steps_executed: int = 0
    tool_calls_executed: int = 0
    listings_recorded: int = 0
    in_domain_count: int = 0
    attachments_downloaded: int = 0
    recipe_saved: bool = False
    recipe_proposed: bool = False
    summary: str = ""
    tokens_used: int = 0
    duration_seconds: float = 0.0
    errors: List[str] = Field(default_factory=list)
