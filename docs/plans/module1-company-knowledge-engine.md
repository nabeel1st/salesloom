# Module 1 — Company Knowledge Engine: Redesign Plan

> **Status:** Implemented (P0–P7) · **Date:** 2026-12-18 · **Replaced:** `engines/rag/` (removed in P6)
> **Scope:** Module 1 only. Historical bid archives and proposal drafting are Module 2.

---

## 0. Decisions already agreed

| # | Topic | Decision |
|---|---|---|
| D1 | Privacy | Cloud LLM use is permitted, but the **pipeline itself** must make leakage impossible: no private data leaves except through a profile-specific view, minimized to what the task needs. |
| D2 | Unlabeled data | Sensitivity comes **from the schema, per field**. Nothing is ever "unlabeled"; the schema default is `internal` (fail-closed). |
| D3 | Gate 1 human answers | Used **immediately** for the current RFP (parallel, no waiting). A checkbox *"Update company knowledge"* creates a **pending suggestion**; an admin approves before it changes the pack. |
| D4 | Schema | System accepts **only a registered, versioned schema** and builds everything from it. No hardcoded keys in code. |
| D5 | Corpus | **One comprehensive Company Data Pack** is the source of truth. Evidence files (certificates, audited statements, contracts) are proof attachments referenced by ID, not indexed content. Historical bids → Module 2. |
| D6 | RFP search | Tender-document indexing moves out of the company engine; both use one shared search utility. |
| D7 | Roles | Single role today (admin). Permissions are **config-driven** (role → actions) so new roles need no code changes. |
| D8 | Reranker | Removed unless a labeled benchmark shows a meaningful gain. **Decided 2026-12-18: kept.** On 46 labeled queries the cross-encoder (top 10, score floor −6) lifted MRR 0.86→0.93, hit@1 0.75→0.875 and "nothing relevant" detection 50%→100%, for about +0.3 s per query. Configurable; if the model is missing, search reports `reranked: false`. |
| D9 | Code | Lean rewrite (not a patch of the old engine): remove over-engineering, duplicated paths, dead config, unused dependencies. |
| D10 | Data first | The current company data files are **inputs to be audited, not truth**. The pack is rebuilt (by Gemini, from the source documents) directly in schema v1 and validated before any engine work depends on it. |
| D11 | Minimize at ingestion | Personal data (CNIC, emails, phones, account numbers, IBAN/SWIFT) is **not stored in the pack at all**. Data that is never ingested cannot leak. |
| D12 | Controlled vocabularies | Statuses, sectors, disclosure modes and capabilities are closed enums or taxonomy IDs, so matching is deterministic instead of heuristic text parsing. |

---

## 1. The assignment (what this engine is for)

**Input:** a Company Data Pack that validates against the registered schema, plus evidence files.

**Outputs:**

| Output | Consumer | Purpose |
|---|---|---|
| **Validation & Health Report** | Admin (Knowledge UI) | Is the data *enough and healthy*? Missing required fields, expired certificates, stale financials, broken evidence links, readiness score. |
| **Facts Register** (typed) | Gate 1 Qualifier, Discovery fit | Deterministic eligibility checks (yes/no, thresholds, validity dates, counts) with field-level citations. |
| **Governed Retrieval** | Qualifier (past-performance & capability similarity), KB Chat | Fuzzy evidence search over cards generated from the pack, filtered by consumer profile. |
| **Company Profile + Policy Rules** | Qualifier, Chat, Discovery | Deterministic profile summary and admin-authored exclusion/red-flag rules. |

**Hard rule:** every output is produced through a **view** for a consumer profile (`internal` or `external`). PII fields are never projected anywhere.

**Non-goals (Module 1):** historical bid archive, proposal drafting, RFP parsing, multi-company tenancy.

---

## 2. Why redesign (audit summary)

Confirmed against the live index (158 chunks, 2 files):

- **Leaks (critical):** fail-open default tier (`public_proposal_safe`); tier not inherited on recursion; uploaded PDF/DOCX always public; restricted client names in `section_path` (7 restricted-defense chunks); **10 personnel emails** and some personnel records tagged public; rate cards & financial history reach the `public_proposal` profile with 59/86 figures visible.
- **Ground-truth poisoning:** Gate 1 answers auto-written into `authoritative/` as canonical truth (public tier, 1.35× boost) and into the master profile.
- **Wrong verdicts:** no relevance floor; arbitrary-record fallback cited as evidence; unreviewed auto-derived red-flag rules force REDs; qualifier grounding checks **file names only**, so any claim citing the single profile file "validates".
- **Reliability:** silent BM25-only degradation; non-atomic 3-file index writes without locks; full sync triggered on the read path; `archived` still retrieved; 44% of the index is file-registry noise.
- **Over-engineering:** ~2,660 lines + LanceDB + FastEmbed + rank_bm25 + ONNX cross-encoder for 158 chunks (reranker 2.7 s/query vs 32 ms; ~3 GB RSS); two fusion methods (one dead); two BM25 implementations; six retrieval entry points; three identical config loaders; two identical model caches; 42 hand-rolled JSON/`except Exception` blocks while `server/shared/io.py` already has safe utilities; legacy-migration code in a fresh repo; two profile compilers; 37 exports (~15 used); benchmark code shipped in the production package; `watchdog` dependency unused.

### 2b. Company data audit (`company_master_profile.json` + `documents_metadata_registry.json`)

**What the data gets right (keep):**
- Financial arithmetic reconciles (GP = NR − COGS; WC = CA − CL; the stored 2-year average is correct).
- All 58 dates are ISO `YYYY-MM-DD`.
- 60/60 document references resolve to the registry.
- Per-record sensitivity and per-document disclosure intent already exist.
- A self-identified readiness checklist exists.

**Problems:**

| # | Problem | Impact on the system |
|---|---|---|
| 1 | A **submitted proposal** is listed as past performance. | Counted as experience → false GREEN. |
| 2 | Free text where enums are needed: 20 project statuses (45 projects), 26 sectors, 47 disclosure policies (62 docs), registration statuses with embedded notes. | Every consumer needs parsing heuristics; deterministic checks impossible. |
| 3 | 132 capability tags, **125 used once**; no taxonomy. | "≥ N similar projects" cannot be counted; matching falls back to fuzzy search. |
| 4 | **No scope text, no start/end dates, no completion-certificate links for any of the 45 projects.** | Similarity and recency requirements cannot be answered. |
| 5 | Contract values in **8 shapes**, 3 currencies, mixed tax basis, 4 null + 3 blank. | Value thresholds unreliable. |
| 6 | 5/8 registrations without expiry (incl. ISO 27001); tax IDs stored apart from registrations. | Validity on the bid date cannot be checked. |
| 7 | Personal data stored: 10 emails, 8 phones, 8 CNICs, 2 account numbers + IBANs. | Leak surface with no business use in Module 1. |
| 8 | Stored derived/stale values (`years_in_operation_as_of_dec_2026`, `two_year_average_…`); financial tables duplicated as markdown. | Silent staleness and double sources of truth. |
| 9 | Project IDs encode client acronyms (including restricted defense work). | Restricted identity leaks through IDs even when names are masked. |
| 10 | Financials: FY2023 has 2 of 13 metrics; only 2 full years. | Fails common "3 years audited" criteria; must surface as a gap. |
| 11 | Key personnel: names, titles and contacts only; no qualifications, experience or CVs. | Key-staff criteria cannot be assessed. |
| 12 | Evidence registry: **0/62 files present** in the system; process metadata (dedup logs, corpus stats, extraction notes) mixed into company data (44% of index cards). | Attachments and health checks impossible; index noise. |

**Data the system needs that is not in the sources yet** (to be confirmed by the Gemini gaps report): expiry dates for all certificates, ATL status with check date, PEC and procurement-portal registrations, a third audited year, bank solvency letter, completion certificates, key staff CVs, OEM authorization letters (MAF), further ISO/CMMI certifications, litigation/blacklisting statements.

---

## 3. Design principles

1. **Schema is the program.** Sections, field types, sensitivity, PII, facts, card templates, health rules — all declared in the schema. Code is generic.
2. **Fail-closed by construction.** Sensitivity is assigned by the schema, not inferred. Records may *raise* their sensitivity, never lower it. PII is never projected.
3. **Data minimization at the LLM boundary.** Comparisons (turnover ≥ X, cert valid on date) run **locally**; the LLM receives verdicts and minimized facts, not raw confidential values, unless the profile explicitly allows it.
4. **Deterministic first, LLM last.** No LLM in building the profile, facts or policy rules.
5. **One utility per job.** One loader, one view function, one search utility, one build routine, shared I/O helpers.
6. **Config over code.** Sensitivity levels, consumer profiles, permissions, search settings, health rules live in YAML.
7. **Observable, never silent.** Degraded modes (e.g. embeddings unavailable) are reported in build status and health, not swallowed.

---

## 4. Target architecture

```mermaid
flowchart LR
    Admin["Admin\n(upload pack / evidence,\napprove suggestions)"] --> Pack["company_data/pack/\ncompany_pack.json\n(registered schema v1)"]
    Schema["schema/company_pack.v1.schema.json\n(types + x-sensitivity + x-fact + x-card)"] --> Val
    Pack --> Val["pack.py\nload + validate"]
    Val --> Health["Health Report\n(gaps, expiry, readiness)"]
    Val --> Build["build.py\natomic versioned build + lock"]
    Build --> Facts["facts.py\nTyped Facts Register"]
    Build --> Cards["records.py\nCards from schema templates"]
    Cards --> Index["server/shared/search.py\nBM25 + dense (numpy) + RRF\n+ relevance floor"]
    Build --> Profile["build.py\nDeterministic profile + bid policy"]
    Facts & Index & Profile --> Views["privacy.py\nView.project(item)\ninternal | external"]
    Views --> Q["Gate 1 Qualifier"] & D["Discovery fit"] & C["KB Chat / MCP"]
    Q -- "answer + checkbox" --> Sugg["suggestions.py\npending → admin approve → JSON patch"]
    Sugg --> Pack
```

### Package layout (proposed rename `engines/rag` → `engines/knowledge`)

The engine is "company knowledge"; retrieval is one part of it. All consumers are migrated anyway, so the rename costs nothing extra. (Keeping `engines/rag` is acceptable if preferred.)

*As built (flat; one job per file):*

```text
engines/knowledge/
├── __init__.py                  # public API
├── __main__.py                  # CLI: validate | health | build | status | search | bench
├── config.yaml                  # paths, privacy (levels, profiles, disclosure, PII net, bands), search, build, profile
├── company_pack.v1.schema.json  # the registered pack schema (+ x- annotations)
├── pack.py                      # partial dates, load / validate / save (versioned + audited), health report   ~270
├── records.py                   # schema walk -> records, templates, cards                                      ~145
├── privacy.py                   # View: what each profile may see                                               ~100
├── facts.py                     # typed facts + local evaluation + fact catalog                                 ~175
├── build.py                     # atomic versioned build (incl. company profile) + serving                      ~215
├── suggestions.py               # Gate 1 suggestions -> admin approval -> new pack version                      ~100
└── (bench → benchmarks/knowledge_search.py)  # search benchmark on labeled queries                                           ~70
server/shared/search.py          # generic hybrid search (company cards now, RFP text in P5)                    ~170
server/api/routes/company.py     # /api/company routes, permission-guarded                                       ~95
server/core/permissions.yaml     # role -> actions (+ permissions.py, deps.require_permission)
company_data/                    # data, outside the code tree (git-ignored)
├── pack/company_pack.json       # + versions/ (every replaced version)
├── evidence/                    # proof files
├── eval/search_eval.yaml        # labeled search queries
├── suggestions.json, audit.log
└── .build/<signature>/          # immutable builds + CURRENT-<time>-<signature> marker
```

**Size:** about 1,140 lines of engine, plus 170 for search and 95 for routes, against about 2,660 in the old engine. `lancedb`, `rank-bm25` and `watchdog` go in P6. The reranker stays (D8).

---

## 5. Company Data Pack — Schema v1 (proposal)

**Format:** standard **JSON Schema (draft 2020-12)** with a few `x-` annotations. Why: validation via the already-installed `jsonschema` library, editor autocomplete/validation in VS Code for the admin, versioning, no bespoke schema language.

**Annotations:**

| Annotation | Meaning |
|---|---|
| `x-sensitivity` | `public` · `internal` · `restricted` · `pii`. Default for any field without it: inherited from parent; root default `internal`. |
| `x-sensitivity-field` | Name of a record field allowed to **raise** that record's level (e.g. a project marked `restricted`). Can never lower it. |
| `x-restricted-abstract` | Template for the anonymized form of a restricted record (e.g. `"{client_sector} sector · {award_year} · {capability_tags} · value band {value_band}"`). |
| `x-fact` | How a field becomes facts (`bool`, `number`, `date_validity`, `count`, `set`) and its fact-id pattern. |
| `x-card` | Card template for retrieval (title + body fields). Fields not listed never enter cards. |
| `x-health` | `required` / `recommended`, freshness rules (e.g. financials older than 18 months → warning). |
| `x-disclosure` | Per-profile disclosure for numeric facts: `value` · `band` · `verdict_only` · `withheld`. |

### Section mapping: current profile → v1

Built from your real `company_master_profile.json`. Main structural changes: **long format for year-based data** (removes `fy2025_*` hardcoding), **merged duplicates**, **derived values computed instead of stored**.

| v1 section | From current | Default sensitivity | Notes |
|---|---|---|---|
| `meta` | `schema_version`, `generated_at` | internal | `pack_version`, `updated_at`, `updated_by`. `chunking_policy` dropped (engine concern). |
| `company` | `corporate_identity` (identity part) | **public** | legal name, aliases, entity type, incorporation country/date. `years_in_operation` **computed**, not stored (today's `..._as_of_dec_2026` goes stale). |
| `registrations[]` | `statutory_registrations_and_certifications` **+ `tax_identifiers`** | **public** | One list: `kind` (tax · statutory · certification · enlistment), authority, number, issue/expiry, status, `evidence_ids`. Facts: `registration:<code>.held`, `.valid_on(date)`. |
| `offices[]` | `offices_and_facilities` (active + historical) | public (address) / internal (landline) | Historical addresses become `status: superseded` instead of a second list. |
| `workforce[]` | `workforce_headcount` | internal, external disclosure `band` | `{fiscal_year, year_end, average}` rows. |
| `ownership` | `beneficial_ownership_and_shareholding` | internal | Shareholder `cnic` → **pii**. |
| `key_personnel[]` | `key_personnel_identified_from_contracts` | internal | `email`, `phone`, `cnic` → **pii** (never projected). |
| `banking` | `banking_and_credit_facilities` | internal | Account numbers / IBAN → **pii**. Guarantees as `{fiscal_year, amount}` rows. |
| `financials` | `financial_history` | internal, external `verdict_only` | Audit info + `metrics[]` as `{metric, fiscal_year, value, currency}` rows. Averages/sums **computed** by facts. `markdown_tables` dropped (derived or kept as evidence). |
| `rate_cards` | `commercial_rate_cards_and_pricing_benchmarks` | internal | Never external. Structured rows instead of a markdown table. |
| `projects[]` | `past_performance_portfolio` | internal; record may raise via `sensitivity` | Opaque `project_id` (current IDs encode client acronyms, including restricted ones). `restriction_reason` (defense · official_secrets) selects the abstract template. Value band computed. |
| `capabilities[]` | `capability_matrix_and_oem_ecosystem` | **public** | domain, sub-capabilities, OEM/tech stack. |
| `policy` | *(new; replaces auto-derived red flags)* | internal | Admin-authored `exclusions[] {id, statement, patterns[], severity}` and `commercial_limits` (min contract value, payment terms, LD cap). |
| `evidence[]` | `documents_metadata_registry.json` | internal | Document registry: id, file, type, dates, sensitivity. **Metadata only, not cards** (removes the 44% index noise). |
| *(removed)* | `rfp_readiness_supplementary_data_checklist` | — | Becomes schema `x-health` rules; the health report computes gaps. |

### Example (abridged)

```json
"registrations": {
  "type": "array",
  "x-sensitivity": "public",
  "x-card": { "title": "{kind}: {authority} {code}", "body": ["number", "status", "issue_date", "expiry_date"] },
  "x-fact": { "id": "registration:{code}", "type": "date_validity", "valid_from": "issue_date", "valid_to": "expiry_date" },
  "items": {
    "type": "object",
    "required": ["kind", "code", "authority", "status"],
    "properties": {
      "kind": { "enum": ["tax", "statutory", "certification", "enlistment"] },
      "code": { "type": "string", "description": "Stable key, e.g. fbr_ntn, iso_27001, pec" },
      "authority": { "type": "string" },
      "number": { "type": "string" },
      "issue_date": { "type": "string", "format": "date" },
      "expiry_date": { "type": ["string", "null"], "format": "date" },
      "status": { "enum": ["active", "expired", "pending", "superseded"] },
      "evidence_ids": { "type": "array", "items": { "type": "string" } }
    }
  }
}
```

**The full schema is in [`engines/knowledge/company_pack.v1.schema.json`](../../engines/knowledge/company_pack.v1.schema.json)** (valid JSON Schema 2020-12), and it supersedes the mapping table above where they differ:
- Personal-data fields don't exist at all (D11).
- `key_personnel` holds professional data only.
- `capabilities.taxonomy` drives project matching.
- `projects` require `scope_summary`, `role`, normalized `contract_value` and a `disclosure` object.
- `evidence` carries a normalized `disclosure` (`attachable`, `mode`, `client_consent_required`).
- `policy` entries carry `proposed` until an admin confirms them.

**No migration code.** The pack is produced directly in v1 by Gemini from the source documents ([build instructions](../company-data-pack/GEMINI_BUILD_INSTRUCTIONS.md)) and checked with `python -m engines.knowledge validate`, which runs schema, cross-reference and PII checks (`health` prints the data-health report). This removes `migrate_legacy()` from the engine.

---

## 6. Components

### 6.1 Pack loader & validator — `pack.py`
- Loads the pack, validates against the registered schema version (`meta.schema_version` must match a registered schema; otherwise rejected).
- Errors reported with JSON pointers (`/projects/12/award_date: not a date`).
- **Health report:** required/recommended coverage, expired or expiring registrations (configurable window), financial freshness, evidence links resolving to existing files, sensitivity summary, readiness score per Module 1 lens. This is the "enough, healthy data" answer.

### 6.2 Facts register — `facts.py`  *(the colleague's yes/no idea, extended)*
Typed facts, each with `fact_id`, value, `source_pointer` (JSON pointer = citation), `evidence_ids`, `valid_to`, sensitivity.

| Type | Example requirement | Evaluated locally as |
|---|---|---|
| `bool` | "Registered with FBR" | `registration:fbr_ntn.held == true` |
| `date_validity` | "ISO 27001 valid on bid date" | `valid_on(registration:iso_27001, deadline)` |
| `number` (+period/aggregate) | "Avg turnover ≥ PKR 500M over 3 years" | `avg(financials.net_revenue, last=3) >= 5e8` |
| `count` | "≥ 5 similar projects ≥ PKR 50M" | `count(projects where tags∩X and value>=5e7) >= 5` (similarity via search) |
| `set` | "Partner of Cisco" | `"cisco" in capabilities.oem_stack` |

**Privacy flow for Gate 1:**
1. LLM reads the RFP (not private) plus the **fact catalog** (fact IDs and types, *no values*) and emits structured criteria: `{req_id, fact_id, operator, threshold}`.
2. The engine evaluates locally → `MET / NOT_MET / UNKNOWN` + citation pointer + evidence IDs.
3. The LLM receives verdicts and only the disclosure level the profile allows (`x-disclosure`).
4. Anything not expressible as a fact falls back to governed retrieval (6.4) and is marked as such.

### 6.3 Privacy — `privacy.py`
One function: `project(obj, profile) -> obj`, applied to facts, cards and profile before they leave the engine.
- *As built (P2):* `records()` walks the pack with its schema once. `x-sensitivity` and `x-disclosure` inherit downwards; a list's `x-sensitivity-field` raises a record's level, never lowers it (projects and evidence declare `public` as the floor and each record's required `sensitivity` raises it).
- For the external profile, each record's `disclosure.mode` also applies (`config.yaml: privacy.disclosure_modes`). Internal-level records stay out of external output even when marked attachable (fail-closed; switchable per profile).
- Evidence `file_name` never leaves the engine. Restricted evidence is abstracted like restricted projects, because its file names, issuers and titles identify clients.
- A safety-net scrub replaces PII patterns, and any identifying string of a restricted record (`identifying_fields`), wherever else it appears.
- **Levels (configurable):** `public`, `internal`, `restricted`, `pii`. The current six tiers collapse into these; the three confidential variants behaved identically.
- **Profiles (configurable):** `external` (public only; proposals) and `internal` (public + internal + restricted-as-abstract; qualifier, chat, discovery). Current `internal_qualification` and `internal_kb_qa` are identical and merge.
- `pii` is never projected. `restricted` is replaced by its `x-restricted-abstract`, **including IDs, titles and paths**.
- The regex scrubber stays only as a **safety net** on free-text fields (CNIC, mobile, IBAN, **email, landline, NTN-in-text** added).

### 6.4 Cards & search — `records.py` + `server/shared/search.py`
- Cards are generated from `x-card` templates: one card per record, sensitivity attached, **stable IDs** = hash of JSON pointer (citations survive rebuilds).
- `search.py` is a generic utility used for company cards **and** RFP text (D6):
  - BM25 (one pure-Python implementation) + dense vectors (FastEmbed `bge-small`, cosine in **numpy**, in memory) → RRF.
  - **Relevance floor** (configurable); **no arbitrary fallback**; returns `found: false` when nothing qualifies.
  - Filtering by profile happens **before** ranking, so restricted text never influences scores.
  - Embedding failure → BM25-only **with `degraded: true`** surfaced in results, build status and health.

### 6.5 Profile & policy — in `build.py`
- Deterministic, schema-driven summary (no LLM, no hardcoded keys): which sections and fields appear in the profile is declared in the schema/config.
- Red-flag rules come **only** from admin-authored `policy.exclusions` plus qualifier manual rules. No heuristic or LLM-derived rules.

### 6.6 Build — `build.py`
- Build = validate → facts → cards → embeddings → profile, written to `.build/<signature>/`, then an atomic switch of the `current` pointer. Old builds pruned (keep N).
- File lock prevents concurrent builds; reads never trigger builds.
- One small pack rebuilds in seconds, so no incremental-diff machinery is needed.
- Build status and history (replacing the module-global job dict) are kept for the UI.

### 6.7 Suggestions queue — `suggestions.py`  *(D3)*
- The Gate 1 answer is used immediately for the current RFP (workspace-scoped).
- If the checkbox is ticked, a suggestion is created: `{target_pointer, proposed_value, rfp_id, requirement, proof_evidence_id, author}`. The UI helps choose the target field (or "attested statement" for free text, with a sensitivity level).
- An admin sees a diff → approve (JSON patch applied, pack version bumped, rebuild, audit log) or reject.

### 6.8 Permissions — `server/core/permissions.yaml`  *(D7)*
```yaml
roles:
  admin: ["knowledge.*", "qualification.*", "discovery.*"]
actions:
  knowledge.pack.upload: "Upload/replace the company data pack"
  knowledge.suggestion.approve: "Approve knowledge suggestions"
```
- A FastAPI dependency `require_permission("knowledge.suggestion.approve")` replaces ad-hoc checks. Today the single role holds everything; adding a role is a YAML change.
- The current auth stores a fixed `"Bid Lead"` role; this maps it into the config.

---

## 7. Consumer migration

| Consumer | Today | After |
|---|---|---|
| Qualifier `context_pack.py` | 5 keyword "lenses" over RAG + company markdown | Facts catalog + local verdicts for eligibility; search only for past-performance/capability similarity; internal profile view. |
| Qualifier `engine.py` grounding | Validates citations by **file name** | Validates `fact_id` / card ID / JSON pointer exists in the current build. |
| Qualifier `validator.py` | Auto-derived red flags from `company_context.json` | `policy.exclusions` + manual rules; missing-citation downgrade unchanged. |
| Discovery `capabilities.py` | Parses `company_master_profile.json` directly (bypasses governance) | Reads capability facts through the engine facade. |
| `chat_service.py` (KB chat) | RAG + company markdown | Internal view; search with relevance floor; "not found" handled honestly. |
| `chat_service.py` (RFP chat) | `sync_workspace_rfp` inside the RAG engine | Qualifier/workspace uses `server/shared/search.py` directly. |
| `module1_server.py` (MCP) | Retriever + compiler | Facade calls; profile hard-locked to `internal`. |
| `routes/knowledge.py` | Free upload to buckets, version overrides, sync | Pack upload + validate + health, evidence upload, suggestions approve/reject, build status. Permission-guarded. |
| `routes/qualification.py` | `record_verified_capabilities_to_kb` writes truth | Create suggestion when checkbox is ticked. |
| `runner.py` / `stage_handlers.py` | `public_proposal` profile | `external` view. |
| Frontend | Knowledge buckets UI, sync banner | Health report, suggestions queue, Gate 1 checkbox, build status. |

---

## 8. Removal list

- **Delete:** LanceDB indexing, `relative_score_fusion` + weights, duplicate BM25 path, cross-encoder reranker (per D8), `retrieve_batch`/`search`/`query`/`_retrieve_ranked*` → single `search()`, legacy manifest/`source_of_truth` handling, version-override files, lifecycle overrides (replaced by `status` fields in the schema), both LLM and heuristic profile compilers, `_derive_keyword_patterns`, `record_verified_capabilities_to_kb`, `sync_workspace_rfp`, bucket-scan helpers, the module-global sync job dict, `benchmark.py` from the package (moves to `tests/`).
- **Dependencies:** remove `lancedb`, `rank-bm25`, `watchdog`.
- **Data:** `authoritative/` + `historical/` buckets → `company_data/pack` + `company_data/evidence`.

---

## 9. Delivery phases

| Phase | Deliverables | Acceptance criteria | Est. |
|---|---|---|---|
| **P0 Data pack v1** *(parallel with P1)* | Gemini builds `company_pack.json` + `data_gaps_report.md`; admin reviews; evidence files copied to `company_data/evidence/` | `python -m engines.knowledge validate` reports VALID; admin signs off the gaps report; evidence files present for all `E-xxx` IDs. | 1–2 d elapsed (review loop) |
| **P1 Foundations** ✅ | Register schema v1 in the engine, `pack.py` (load/validate/health), slim config, `permissions.yaml` | The P0 pack loads; invalid packs are rejected with pointers; the health report reproduces the gaps report's critical items. **Done 2026-12-18:** real pack VALID; 20 tests pass. | 1.5 d |
| **P2 Privacy & projections** ✅ | `privacy.py`, `facts.py`, `records.py` | **Leak suite passes:** 0 emails/CNIC/IBAN/account numbers in any projection; no restricted client name in any ID, title, path or text; external profile exposes no internal/financial figures. **Done 2026-12-18:** 29 tests incl. a data-driven leak suite on the real pack (restricted identifying strings, all evidence file names, PII, financial figures, personnel names); ~420 lines. | 2 d |
| **P3 Search & build** ✅ | `server/shared/search.py`, `build.py` | Labeled eval set (~40 queries with hand-marked relevant cards); recall/MRR reported; relevance floor tuned; reranker decision recorded; build atomic under concurrent requests; query < 100 ms. **Done 2026-12-18:** 40 answerable + 6 unanswerable queries (`company_data/eval/`, `python -m engines.knowledge bench`). Results: recall@5 0.96, MRR 0.93, hit@1 0.875, unanswerable correctly empty 100%. Latency: hybrid 9 ms, with reranker ~0.4 s p50 (the 100 ms target is traded for D8; Gate 1 fact checks don't search). One index per profile is built from already-projected cards. Builds are versioned under `.build/<signature>/` and switched by an atomic `CURRENT-*` marker that readers never open; concurrent readers stay safe on Windows. 10 tests. | 2 d |
| **P4 Profile, policy, suggestions** ✅ | profile in `build.py`, `suggestions.py`, `/api/company` routes, `require_permission` | Profile deterministic (same pack → same bytes); approve applies patch + rebuild + audit entry; reject leaves pack untouched. **Done 2026-12-18:** the profile is built per privacy profile at build time. Red flags and commercial limits count only when an admin confirmed them (`x-active-when: proposed=false`). Suggestions are validated at creation, re-applied to the latest pack on approval, and saved as a new version (previous kept in `versions/`) with an audit line and a rebuild. 12 routes, each permission-guarded. The engine was also flattened to one folder with one config file. 70 tests. | 2 d |
| **P5 Consumer migration** ✅ | Qualifier (facts evaluation, pointer citations), validator, discovery, chat, MCP, runner, frontend views | Module 1 end-to-end test green (discovery → Gate 1) on the migrated pack; no imports of the old engine remain. **Done 2026-12-18:** the qualifier asks the LLM for criteria over the fact catalog and evaluates them locally (verdicts in `fact_checks`); citations are card ids or uploaded proofs. Discovery fit, the capability registry, chat (`search_rfp` replaces the per-workspace RFP index), MCP (`check_company_facts` added), runner and Module 2 stage handlers read `engines.knowledge`. `/api/knowledge` removed; KB chat moved to `/api/company/ask`. Access uses a separate `system_role` (admin only); grant it with `python -m server.core.permissions grant EMAIL admin`. The Gate 1 checkbox is opt-in and queues a note-only suggestion; an admin supplies the pack change on approval. Frontend: one Company Knowledge page (build status, data health, suggestions queue, pack upload, rebuild, chat), shown to admins only; 6 sync-era components deleted. 136 tests pass, including live Groq runs from discovery to Gate 1 on the real pack. | 3–4 d |
| **P6 Cleanup & docs** ✅ | Delete old package and dependencies, README, test-based benchmark | **Done.** `engines/rag` deleted (old data archived in git-ignored `company_data/archive/`); `lancedb`, `rank-bm25`, `watchdog` removed; packaging switched to auto-discovery so a clean install includes every package and its YAML/JSON config. Hard-coded limits moved to config with `Allowed:` comments (knowledge `api`/`chat`/`agents`, qualifier `llm`/`context_pack`/OCR tokens, discovery `capability_scoring`, orchestrator, root). 70 unused `kb-*` CSS rules removed; `tests/workflow.test.ts` imports fixed (3 pass). Agent prompts and READMEs no longer mention the old RAG. | 1 d |
| **P7 Adding knowledge & benchmarks** ✅ | `intake.py`, suggestions with attachments, re-check of open bids, yes/no benchmark | **Done 2026-12-18.** (1) **Adding records:** `GET /api/company/record-types` returns every record list in the schema (where new records go, key field, JSON Schema without engine annotations) so forms are generated, not hand-written. (2) **Attachments:** `POST /api/company/suggestions` (multipart) takes changes plus proof files; a file's evidence record is referenced as `NEW-1`… and gets its `E-xxx` id and file name only on approval, so pending suggestions never clash. Files wait in `company_data/pending/` and are deleted on rejection. Admins can pass `apply: true` to approve at once. (3) **AI pre-fill** (`POST /api/company/prefill`): text is read locally, personal data removed, and the file is sent only if `intake.ai_prefill` allows its sensitivity (restricted never). The proposal is validated against the schema and returned for review; it is never saved. (4) **Re-check:** after every knowledge change, bids still at Gate 1 have their stored criteria re-evaluated locally (no LLM). Changed requirements get a new status and the overview shows what changed; approved Gate 1 reports are never touched (`intake.recheck_open_bids`). (5) **Yes/no benchmark** (`python -m engines.knowledge bench --facts`, 33 labeled requirements on the real pack): the first run found false NOT_METs from unrequested `status` filters, self-converted currencies and a misspelled fact name. Criteria rules were tightened and the catalog now lists allowed filter values from the schema. After: 94% exact, 100% safe, 0 false MET, stable over 3 runs (~7 s, ~8k tokens per 33 requirements). Search benchmark unchanged: recall 0.96, MRR 0.93, unanswerable correctly empty 100%. | 1.5 d |

**Total ≈ 11–12 dev days** plus the P0 review loop. P0 saves the migration code, and its taxonomy and enums simplify P2 and P5. Each phase is independently mergeable and leaves the system working.

**Interim risk:** the current engine leaks into the `public_proposal` profile. Until P2 lands, do not use proposal drafting (Module 2) output externally.

---

## 10. Testing strategy

- **Leak regression tests:** one test per audit finding (fail-open default, inheritance, uploads, `section_path`, emails, rate cards, restricted IDs).
- **Golden facts set:** 33 requirement → expected verdict cases on the real pack (`company_data/eval/facts_eval.yaml`, `bench --facts`). It tracks exact and safe accuracy, and the safety metric `false_met`, which must stay 0. Re-label the cases when the pack changes.
- **Retrieval eval:** labeled query set; metrics tracked in CI-friendly JSON, not a generated marketing README.
- **Schema tests:** valid/invalid packs, migration round-trip, version mismatch rejection.
- **Contract tests** for each consumer of the facade.

---

## 11. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Gemini mis-extracts or invents values | Hard "never invent" rules, evidence IDs on every record, pack validation, gaps report, and admin spot-checks of high-impact fields (registrations, financials, project values). |
| LLM maps a requirement to the wrong fact | Verdicts carry the fact pointer; the UI shows "matched via fact X"; low-confidence mappings → YELLOW for human review. |
| Schema too rigid for future data | Versioned schemas + `attested_statements[]` section for free-text facts with sensitivity; new fields = schema version bump, no code change. |
| Removing the reranker lowers quality | Decision gated by the labeled benchmark (D8). |
| Frontend scope grows | Phase P5 limits UI to health report, suggestions queue, checkbox, build status. |

---

## 12. Open items

1. Rename `engines/rag` → `engines/knowledge`: recommended; confirm.
2. Expiry warning window for registrations (default proposal: 60 days before bid deadline).
3. Financial freshness threshold (default proposal: warn if latest audited year is older than 18 months).
