# Procurement Discovery Engine (`engines/discovery/`) — System & Submodule Benchmark

This benchmark evaluates **`engines/discovery/`** as a universal, production-oriented discovery subsystem — comparing both the **complete module** against industry platform approaches and **each internal submodule** against competing tools/techniques, with engineering reasons and upgrade recommendations.

---

## 1. Whole-Module System Benchmark (`engines/discovery/` vs. Industry Approaches)

| Evaluation Axis | Our Engine (`engines/discovery/`) | OpenClaw Native Runtime (`browser-automation` + `web-readability` + `xai`) | Cloud Scraping SaaS (`Firecrawl` / `Apify` / `Browserless`) | Uncached Static Scripts (`requests` + fixed XPath) |
| :--- | :--- | :--- | :--- | :--- |
| **Execution Pattern** | Hybrid: Day-1 LLM Recipe Discovery → Day-2+ **`0`-token** CSS replay (`fetcher_chain`) | LLM-in-the-loop snapshot/action cycle on every run | Managed external headless browser + cloud proxy queue | Hardcoded per-site HTML script; breaks on DOM edits |
| **Verified Multi-Portal Throughput** | **`4,850` listings (`14` portals)** in **`117.5s`** (`166` L1 in-domain, `4,684` filtered out) | Unsuited for batch sweeps; no SQLite DB or `filtered/` manifests | High throughput via paid concurrency; per-page credit cost | Fast on static HTML; `0%` recall on JS SPAs/RadGrids |
| **CPU, Cores & RAM Footprint** | **`0.24 – 0.59 / 8` cores**, **`123 – 652 MB` peak RSS**, **`0%` GPU** | **`1,208.7 MB` (`1.21 GB`) peak RSS** on CLI `agent exec` (`~2–3x` heavier) | Offloads CPU/RAM to SaaS cloud (high dollar cost) | `< 100 MB` RSS, single-core |
| **DOM Scale & Truncation Safety** | **`115.9x`** DOM reduction (`904.8 KB → 7.8 KB` capped digest) | Truncates or overflows without custom row chunking | Returns huge markdown payloads needing secondary chunking | No LLM integration |
| **Security & SSRF Isolation** | Strict IP allowlists across Chromium XHR, 5 redirect hops, & downloads; Cloudflare + Imperva WAF isolation; `<untrusted_web_content>` fencing | Relies on Gateway browser profile isolation | Outbound requests & scraped documents leave local trust boundary | Manual if custom-built; often absent |
| **Maintenance & Extensibility** | Clean separation: `config/{settings,sources,dictionaries}.yaml` + `core/` + `agent/` + `Protocol` registries | Coupled to OpenClaw plugin runtime & CDP daemon | Coupled to vendor APIs & schemas | High ongoing breakage when sites redesign |
| **Production Verdict** | **ADOPT (Primary Engine)** | **Keep Optional Secondary Driver** | **Defer (Use Only if Residential Proxy Bypass Approved)** | **Reject** |

> **System-Level Recommendation:** Keep **`engines/discovery/`** as the core Agent 0 production platform. It delivers enterprise multi-portal recall (`4,850` records across 14 heterogeneous government/banking portals) on modest local CPU (`< 0.6` cores, `<= 652 MB` RAM, `0%` GPU), while eliminating recurring per-page LLM spend through adaptive recipe caching.

---

## 2. Submodule-by-Submodule Benchmarks, Rationale & Recommendations

Each submodule inside `engines/discovery/` is benchmarked independently against equivalent tools so upgrades stay localized behind its `Protocol` interface.

### Submodule 2.1 — Page Acquisition & Browser Rendering (`agent/fetcher.py`: `PageFetcherProtocol`)

| Candidate Option | JS / SPA Support | Measured Speed & Footprint | Infra Dependency | WAF / Redirect Safety |
| :--- | :--- | :--- | :--- | :--- |
| **Playwright `1.66.0` + `httpx` Chain (Current)** | **Full Chromium** (`__doPostBack`, Telerik RadGrids, SPAs) | **`2.67s – 3.67s`** std portal; **`0.46 – 0.59 / 8` cores**; **`384 – 514 MB` RSS**; `0%` GPU | Local `.venv` only (`0` external daemons) | Per-hop SSRF check; blocks assets; detects Cloudflare + Imperva |
| **Raw `httpx` / `requests` Only** | None (fails on client-rendered PPRA/EPADS/bank JS tables) | `< 1.0s`; `< 80 MB` RSS | Minimal | Safe redirect checks only |
| **Selenium Grid** | Full Browser | `~1.5–2x` slower startup & higher IPC memory overhead | Java / WebDriver binary management | Manual proxy/route wiring |
| **OpenClaw `browser` Plugin (CDP)** | Full Browser | Exited `1` unless Gateway (`18789`) + CDP Edge (`18800`) actively attached (`running: false`) | External Gateway + CDP profile | Profile-scoped |

* **Why We Use This Stack & Technique:** Heavy procurement portals (e.g., Punjab RadGrid, EPADS, PPRA) render tables via client JavaScript and ASP.NET postbacks, making `httpx`-only scrapers miss active tenders, while Selenium adds heavy WebDriver maintenance. Our ordered **`fetcher_chain: ["playwright", "httpx"]`** with `block_heavy_browser_assets: true` skips `.png/.css/.woff` bandwidth while failing over cleanly to lightweight `httpx` and halting immediately on `401`/Cloudflare/Imperva gates (`3.06s` fast-fail on `bop`).
* **Recommendation:** **Keep `Playwright + httpx` behind `PageFetcherProtocol`**. *Upgrade Trigger:* If authorized public portals require residential JS anti-bot solving at scale, register `Crawl4AI` or `Firecrawl` as a drop-in fetcher key inside `crawling.fetcher_chain` without altering extractors or storage.

---

### Submodule 2.2 — Open Web Search & Recovery (`agent/fetcher.py`: `SearchProviderProtocol`)

| Candidate Option | API Key Cost | Measured Latency & RAM | Reliability Under Burst | Data Privacy |
| :--- | :--- | :--- | :--- | :--- |
| **`ddgs` Multi-Backend (`auto → yahoo → duckduckgo`) (Current)** | **`$0.00`** | **`2.88s`**, **`0.24 / 8` cores**, **`123.2 MB` RSS**, `10` threads | Throttles DDG endpoint under rapid bursts; **`yahoo` fallback recovers `5` direct HTTPS URLs** | Queries public web directly; zero SaaS tracking account |
| **Tavily / Brave Search API** | Paid (`$5–$30+/mo` tiers) | `< 1.0s` REST | **High SLA / Zero HTML throttling** | Sends query to commercial search vendor |
| **OpenClaw `xai` (Grok Search)** | Requires `XAI_API_KEY` + Gateway auth | Exited `1` (`5.73s`) without Gateway credentials | Tied to OpenClaw Gateway | Routes queries through xAI cloud |
| **Self-Hosted SearXNG** | `$0` (infra cost) | Low Python RAM + Docker container | High when self-hosted | `100%` self-hosted meta-search |

* **Why We Use This Stack & Technique:** For pre-onboarding and daily URL recovery (`404`/`403` seed breaks), `$0` zero-config discovery via **`ddgs`** avoids blocking deployment on paid search subscriptions. Filtering out `/go/` redirect wrappers and falling back across `"auto" → "yahoo" → "duckduckgo"` fixes DDG single-backend emptiness while enforcing strict `validate_external_url()` checks on every hit.
* **Recommendation:** **Keep `ddgs` for $0 Tier-1 development**. *Production Upgrade Trigger:* For high-frequency daily cron monitoring across 50+ topics, register **`Tavily`** or self-hosted **`SearXNG`** via `register_search_provider()` and flip `agent_scout.search_provider` in `config/settings.yaml`.

---

### Submodule 2.3 — DOM Extraction & LLM Context Compression (`agent/extractor.py`)

| Candidate Option | Recall on Nested Grids & Icon Links | Output Token Control (`> 900 KB` DOM) | CPU Overhead | Independence from Site Changes |
| :--- | :--- | :--- | :--- | :--- |
| **Leaf-`<tr>` + Icon Fallback + `<= 8K` Digest (Current)** | **`100%` (`50` PPRA, `99` Punjab, `100` EPADS, `836` Sindh Bank)** | **`72.5x – 115.9x` compression** (`905 KB → 7.8 KB`) | Minimal (`BeautifulSoup4` in milliseconds) | Generic heuristics handle most tables; recipes handle edge grids |
| **Naive Text/Anchor Length Filter (`len >= 8`)** | Failed (`6/50` PPRA, `4/99` Punjab — dropped empty-text icon PDFs) | N/A | Minimal | Poor on ASP.NET icon grids |
| **Article Extractors (`web-readability` / `trafilatura`)** | Low on dense procurement `<table>` matrices (designed for prose articles) | Moderate | Low | Strips tabular metadata (`Deadline`, `Tender No`) |
| **Raw HTML / Unsliced Accessibility Dump** | High if model fits | Overflows/truncates context (`> 150K–300K` tokens) | Low | High token bill & frequent JSON truncation errors |

* **Why We Use This Stack & Technique:** Real procurement sites wrap RadGrid data inside outer navigation `<table>` shells and place detail/PDF links behind icon-only `<a>` tags (`""`). Extracting exclusively from **leaf `<tr>` nodes (`not tr.find("table")`)** and resolving tender titles from descriptive `<td>` cells boosts recall from **~6% to 100%** on PPRA/Punjab while the **`<= 8,000`-char Compact Digest** (with `<untrusted_web_content>` prompt-injection wrapping) prevents token overflow.
* **Recommendation:** **Keep `agent/extractor.py` (`BeautifulSoup4` + Compact Digest + externalized `config/dictionaries.yaml`)**. *Upgrade Trigger:* If a portal returns raw JSON XHR APIs instead of HTML, add a thin JSON listing adapter returning identical `ScrapedListing` models.

---

### Submodule 2.4 — Orchestration, Tool Calling & Recipe Learning (`agent/scout.py`: `AgentDriverProtocol`)

| Candidate Option | Day-1 Discovery (Unknown DOM) | Day-2+ Repeat Run (Known DOM) | Error Recovery |
| :--- | :--- | :--- | :--- |
| **`PortalRecipe` Fast-Path + Groq `openai/gpt-oss-120b` ReAct (Current)** | `44.66s`, `37.8K` tokens, learns & validates CSS selectors | **`2.42s`, `0` tokens (`100%` deterministic)** | `tool_use_failed` JSON retry + HTTP `404` root suggestion |
| **Stateless LLM Agent (No Recipe Cache)** | Same as above | **`45s` & `38K` tokens on EVERY portal EVERY day** | Vulnerable to repeating expensive tool loops |
| **Pure Hardcoded Scrapers (No LLM)** | Requires developer code change per new site | Fast (`2–3s`, `0` tokens) | **Zero self-healing** on `404`/redesigns |
| **OpenClaw CLI `exec` Subprocess** | **`54.2s`, `1,208.7 MB` RAM**, failed `model_not_found` (`exit_1`) | No native recipe cache | Requires separate Gateway credentials (`openclaw configure`) |

* **Why We Use This Stack & Technique:** Combining an LLM ReAct explorer (`GroqClient` with strict nullable JSON tool schemas) with persistent **`PortalRecipe` caching** gives the best of both worlds: autonomous adaptation on Day 1 or site redesigns, followed by deterministic `2.4s`, `0`-token execution on routine daily runs.
* **Recommendation:** **Keep Recipe Fast-Path + `groq-direct` primary (`openclaw` optional)**. *Upgrade Trigger:* If air-gapped on-premise LLM inference is mandated, register `ollama` via `register_agent_driver()` and set `agent_scout.driver` in `config/settings.yaml`.

---

### Submodule 2.5 — Domain Relevance Gate (`core/filters.py`: `RelevanceFilterProtocol`)

| Candidate Option | Throughput & Cost | Precision / False-Positive Control | Rule Editability |
| :--- | :--- | :--- | :--- |
| **Boundary Regex + Deadline Gate via `config/dictionaries.yaml` (Current)** | **`< 1 ms` / listing**, **`0` tokens** (`4,684` junk items blocked) | Regex `\b` prevents substring noise (e.g., `ai` in `Maintenance`) | Non-developers edit `config/dictionaries.yaml` directly |
| **Download-All + Parse in Docling (`data-ext`)** | Minutes/GBs wasted parsing road/medical/stationery PDFs | High downstream noise | Expensive bandwidth & disk waste |
| **LLM-Per-Row Classification** | `~200–400 tokens/row` (`~1.5M` tokens for `4,850` rows) | High | High API cost & slow sweeps |

* **Why We Use This Stack & Technique:** Filtering out construction, medical, stationery, and expired notices **before downloading binary attachments** keeps multi-portal storage focused (`166` candidates retained vs. `4,684` ignored across `4,850` scraped records) at zero LLM cost. Separating all keyword lists into [dictionaries.yaml](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/config/dictionaries.yaml) enables instant domain tuning without touching code.
* **Recommendation:** **Keep `keyword_l1` as Gate 1**. *Next Planned Upgrade:* Append `rag_l2` (Level 2 Company Strength semantic scoring against `company_data/`) into `level1_domain_filter.active_filters` once company truth documents are onboarded.

---

### Submodule 2.6 — Storage, Deduplication & Versioning (`core/repository.py` + `config/sources.yaml`)

| Candidate Option | Data Safety & Recovery | Multi-Site Portability | Concurrent Writes |
| :--- | :--- | :--- | :--- |
| **SQLAlchemy 2.0 (`SQLite WAL`) + Atomic `tender_record.json` + `filtered/` JSONs (Current)** | Full SQL index rebuildable solely from disk JSON (`rebuild_sqlite_index_from_archive`); SHA-256 `v1_`/`v2_` corrigenda | Zero-daemon SQLite locally; 1-env-var switch to PostgreSQL (`DATABASE_URL`) | WAL mode + `busy_timeout=5000` |
| **Flat JSON / CSV Exports Only** | Prone to partial-write corruption & slow querying | N/A | Poor concurrency / duplicate risk |
| **Full PostgreSQL + MinIO + Redis Cluster Day 1** | Strong | Production-scale | Heavy local DevOps barrier on single Windows host |

* **Why We Use This Stack & Technique:** Using SQLAlchemy 2.0 over SQLite WAL self-contained inside [engines/discovery/data/](file:///c:/Users/ai.project/rfp-bid-engine/engines/discovery/data/) gives transactional ACID guarantees, instant filtered JSON snapshots for human audit (`candidate_in_domain.json`, `needs_manual_review.json`, `ignored_out_of_domain.json`), structured JSONL run logs, and zero infrastructure setup on Windows—while keeping PostgreSQL migration trivial via `DATABASE_URL`.
* **Recommendation:** **Keep `SQLAlchemy (SQLite WAL) + Atomic Disk Archive`**. *Upgrade Trigger:* Move `DATABASE_URL` to PostgreSQL + S3 object storage when scaling beyond single-node concurrent workers (`> 10` parallel cron runners).

---

## 3. Verified Host Resource & Capacity Baseline

Measured via live `psutil` process-tree instrumentation (`11th Gen Intel(R) Core(TM) i5-1135G7 @ 2.40GHz`, **`4` Physical / `8` Logical Cores**, **`7.71 GiB` RAM**, Integrated **`Intel Iris Xe`** — **`0%` GPU / CUDA required**):

* **Full 14-Site Production Sweep (`run_all_portals`):** **`117.5s`**, **`4,850` listings** (`166` L1 candidates/review, `4,684` filtered), **`652.3 MB` peak RSS**, max **`6` processes**, `0` crashes (`10` ok, `2` WAF `blocked`, `2` upstream `404`/expired-SSL cleanly isolated).
* **Single-Portal Resource Envelope (`Playwright` / `Recipe`):** `2.42s – 3.67s` wall time (dense `836`-row Sindh Bank table: `25.91s`), **`0.46 – 0.59 / 8` active cores**, **`383.8 – 514.1 MB` peak RSS** across `6` processes (`129–137` threads), **`0%` GPU**.
* **Search Envelope (`ddgs`):** `2.88s`, **`0.24 / 8` cores**, **`123.2 MB` peak RSS**, `1` process / `10` threads, **`0` tokens**.
* **Contrast — OpenClaw CLI (`agent exec`):** `54.20s` wall time, **`1,208.7 MB` peak RSS (`~1.21 GB`)**, `7` processes / `93` threads (terminated `exit_1` on `model_not_found`).
