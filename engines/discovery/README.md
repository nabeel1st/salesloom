# Procurement Discovery Engine (`engines/discovery/`) — Agent 0 (`rfp-discovery-scout`)

**Component Scope:** Entry-point Procurement Discovery, Adaptive Crawling, Web Search, Deduplication, Versioned Archiving, HTML Snapshots, and Level 1 Domain Filtering.  
**Downstream Boundary:** Qualified shortlist promotion flows into [engines/qualifier/](file:///c:/Users/ai.project/rfp-bid-engine/engines/qualifier/) (`DocReader` verbatim extraction + Gate 1 `rfp-qualifier` + company knowledge fact checks).

---

## 1. End-to-End Flow Architecture

```mermaid
flowchart TD
    Cfg["config/settings.yaml (Settings: driver | fetcher_chain | search_provider | budgets)"]
    Sites["config/sources.yaml (Dynamic Site Catalog + Optional config/credentials.json)"]
    Dicts["config/dictionaries.yaml (Editable Keywords | WAF Markers | Extractor Lists)"]
    DB[("engines/discovery/data/discovery.db (SQLAlchemy WAL)")]
    Disk[("engines/discovery/data/{portals,recipes,filtered,logs,snapshots}/")]

    Sites -->|"Layer 1: Catalog & SSRF Binding"| Scout["Layer 2: DiscoveryScoutAgent (agent/scout.py)"]
    Cfg & Dicts --> Scout

    Scout -->|"Saved Recipe Hit (0 Tokens)"| Fetcher["Layer 3A: PageFetcherRegistry (agent/fetcher.py)"]
    Scout -->|"New Portal / 404 / Topic Search"| Driver["Registered LLM Driver (groq-direct | openclaw)"]
    Driver <-->|"Bounded 6-Tool Calls"| Fetcher
    Driver <-->|"Fallback / Topic Discovery"| SearchReg["Layer 3B: SearchProviderRegistry (agent/fetcher.py)"]

    Fetcher -->|"HTML + WAF/CAPTCHA Check"| Extractor["Layer 4: Leaf Extractor & <=8K Digest (agent/extractor.py)"]
    Extractor -->|"ScrapedListing[]"| Filters["FilterRegistry (core/filters.py -> keyword_l1)"]

    Filters -->|"CANDIDATE_IN_DOMAIN / REVIEW"| DL["64KB Streaming Downloader (v1/v2 Corrigenda)"]
    Filters -->|"IGNORED_OUT_OF_DOMAIN"| IndexOnly["Index + Filtered JSON Bucket (0 Downloads)"]

    DL --> Disk
    DL --> DB
    IndexOnly --> Disk
    IndexOnly --> DB
```

---

## 2. Clean Separation: Configs, Site Registry, Dictionaries, Code & Data

Every concern lives in its own dedicated file so teams can add/remove portals or edit keywords without touching Python logic or core timeouts:

```text
engines/discovery/
├── __init__.py                 Public package API, CRUD helpers & Protocol registry exports
├── README.md                   Architecture specification, dynamic site management & stack rationale
├── BENCHMARK.md                Universal whole-module & submodule benchmarks with recommendations
├── config/                     All human-editable YAML settings & domain lists
│   ├── settings.yaml           Critical engine settings ONLY (timeouts, concurrency, fetcher_chain, budgets)
│   ├── sources.yaml            Dynamic procurement portal catalog (add/remove/toggle sites cleanly)
│   └── dictionaries.yaml       Editable lists & rules (`domain_keywords`, `security_markers`, `extractor_dictionaries`)
├── core/                       Domain contracts, relevance gates & transactional storage
│   ├── __init__.py
│   ├── schemas.py              Pydantic v2 domain, catalog, and dictionary validation models
│   ├── filters.py              RelevanceFilterRegistry & Level 1 keyword/deadline filter (`keyword_l1`)
│   └── repository.py           SQLAlchemy 2.0 ORM, dynamic `sources.yaml` CRUD, dictionary loader, JSON archives & logs
├── agent/                      Web acquisition, DOM extraction & Agent 0 orchestrator
│   ├── __init__.py
│   ├── fetcher.py              SSRF guards, Imperva/Cloudflare WAF detector, PageFetcherRegistry, SearchProviderRegistry & 64KB downloader
│   ├── extractor.py            Leaf-row HTML table extractor (icon links + RadGrids), recipe executor & <=8K digest
│   └── scout.py                AgentDriverRegistry, bounded 6-tool runtime & `DiscoveryScoutAgent` (`run_portal`, `run_all_portals`)
└── data/                       Self-contained domain storage (gitignored): `discovery.db`, `portals/`, `recipes/`, `filtered/`, `logs/`, `snapshots/`
```

**Optional Secret Credentials (Gitignored):** Drop portal logins into `engines/discovery/config/credentials.json` (`{ "<portal_id>": { "username": "...", "password": "..." } }`) — kept outside `sources.yaml` and never passed to LLM prompts.

**OpenClaw Specialist Workspace:** [agents/qualifier/](file:///c:/Users/ai.project/rfp-bid-engine/agents/qualifier/) (`AGENTS.md`, `SKILL.md`) via scoped MCP tools in [server/mcp/module1_server.py](file:///c:/Users/ai.project/rfp-bid-engine/server/mcp/module1_server.py).

---

## 3. Dynamic Site Management (`config/sources.yaml` Schema & APIs)

Sites are managed declaratively in [sources.yaml](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/config/sources.yaml) or programmatically via [repository.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/core/repository.py) (`PortalSourceCatalog` schema):

```yaml
schema_version: 1
sources:
  - portal_id: "example-portal"
    label: "Example Procurement Portal"
    province: "Federal"
    source_url: "https://procurement.example.gov.pk/tenders"
    fetch_method: "playwright"        # playwright | httpx
    auth_mode: "public"               # public | optional_download_login | credentials
    enabled: true                     # toggle false to pause without deleting
    preserve_previous_on_failure: true
    allowed_domains: ["procurement.example.gov.pk"]
```

* **Add / Update Site:** `add_portal_source(root_dir, PortalSource(...))` — validates URL against SSRF rules, updates `sources.yaml` atomically, and syncs SQLAlchemy `portal_sources`.
* **Toggle On/Off:** `set_portal_enabled(root_dir, portal_id, enabled=False)` — pauses a site dynamically without losing configuration.
* **Remove Site:** `remove_portal_source(root_dir, portal_id)` — removes atomically from `sources.yaml` and disables in DB.

---

## 4. Editable Dictionaries (`config/dictionaries.yaml`)

All domain-tunable lists live cleanly outside code inside [dictionaries.yaml](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/config/dictionaries.yaml) (`DiscoveryDictionaries`):
* **`domain_keywords`:** `include`, `exclude`, `ambiguous_review` (consumed by [filters.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/core/filters.py)).
* **`security_markers`:** `auth_gates` (`g-recaptcha`, `hcaptcha`, `cf-turnstile`, ...) and `waf_blocks` (`attention required! | cloudflare`, `_incapsula_resource`, `403 forbidden`, ...) consumed by [fetcher.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/agent/fetcher.py).
* **`extractor_dictionaries`:** `downloadable_extensions`, `nav_skip_labels`, `generic_anchor_labels`, `non_tender_status_labels` consumed by [extractor.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/agent/extractor.py).

---

## 5. Layer-by-Layer Contracts & Pluggable Extension Hooks

| Layer | Module | Swappable Registry Hook (`config/settings.yaml`) | Input → Output Contract |
| :--- | :--- | :--- | :--- |
| **1. Catalog & Config** | [repository.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/core/repository.py) | `files.sources_file`, `files.dictionaries_file` | `config/sources.yaml` + `config/dictionaries.yaml` → `PortalSource[]`, `DiscoveryDictionaries` |
| **2. Orchestrator** | [scout.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/agent/scout.py) | `register_agent_driver()` · `agent_scout.driver` | `PortalSource` / Query → `0`-token Recipe or ReAct Loop → `AgentScoutRunResult` |
| **3A. Page Fetcher** | [fetcher.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/agent/fetcher.py) | `register_page_fetcher()` · `crawling.fetcher_chain` | Validated URL → `FetchResult` (SSRF + Imperva/Cloudflare WAF checked) |
| **3B. Web Search** | [fetcher.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/agent/fetcher.py) | `register_search_provider()` · `agent_scout.search_provider` | Keywords → `SearchResultItem[]` (SSRF checked) |
| **4. Extract & Filter** | [extractor.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/agent/extractor.py) + [filters.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/core/filters.py) | `register_relevance_filter()` · `level1_domain_filter.active_filters` | HTML → Leaf rows / `<=8K` Digest → `ScrapedListing[]` + `DomainFilterVerdict` |
| **5. Archive & DB** | [repository.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/core/repository.py) | `DATABASE_URL` (`SQLite WAL` ↔ `PostgreSQL`) | `discovery.db` + `portals/.../tender_record.json` + `filtered/*.json` + `logs/crawl_runs.jsonl` |

---

## 6. Bounded Tool Contracts (`AGENT_0_TOOL_SCHEMAS`) & Step Trace

1. **`web_search_tenders(query, site_filters?, max_results?)`** — Executes configured search provider (`ddgs` multi-backend default) and SSRF-validates results.
2. **`inspect_portal_dom(url, portal_id?, click_selector?, search_input?, search_text?, row_offset?)`** — Runs `fetcher_chain`, returns fenced `<= 8,000`-char Compact Digest; surfaces `suggested_root_url` on `HTTP 404` and halts fail-closed on `401`/CAPTCHA/`BLOCKED`.
3. **`fetch_detail_page_links(detail_url, portal_id?)`** — Inspects tender subpage cleanly (`<= 2,000` summary + `.pdf`/`.docx`/`.xlsx`/`.zip` hrefs).
4. **`save_portal_recipe(portal_id, listing_url, row_selector, ...)`** — Saves learned CSS selectors into `data/recipes/<portal_id>.json` and SQLite for `0`-token daily replay.
5. **`record_discovered_listings(portal_id, listings[])`** — Validates `ScrapedListing` items, runs `evaluate_listing_pipeline()`, deduplicates via SHA-256, and atomically updates `discovery.db`, `portals/`, `filtered/`, and `logs/crawl_runs.jsonl`.
6. **`download_tender_files(dedup_key)`** — Streams attachments (`64 KB` chunks, `25 MB` max, `400` PDF pages) exclusively for non-ignored items into immutable `files/v1_...` (`v2_...` on updated checksum).

*See [BENCHMARK.md](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/BENCHMARK.md) for whole-module and per-submodule benchmarks, current stack justifications, resource profiles, and upgrade recommendations.*
