# Module 2: Proposal Generation (from scratch)

> **Status:** MVP implemented 2026-12-18 (see "As built" below) · **Date:** 2026-12-18
> **Scope:** Everything after Gate 1 (Go/No-Go), up to an exported, client-ready proposal.

## As built (differences from this plan)

- **Module 1 unchanged.** No content library, staff schema or case studies were added to the company pack. Where company evidence
  is missing, the writer produces *recommended text* (future tense, listed per section and flagged `recommended_text` for review),
  as decided on 2026-12-18. Staff are not named; roles come from bid inputs.
- **Storage:** JSON files in `workspaces/<id>/proposal/` (`rfp_package.json`, `rfp_index/`, `matrix.json`, `plan.json`,
  `bid_inputs.json`, `sections/*.json` + history, `checks.json`); readable copies in `artifacts/` (02/03/04). No database.
- **Engine:** `engines/proposal/` (package, retrieval, mapping, plan, writer, checks, export; settings in `config.yaml`).
  The old agents (`agents/business-analyst`, `technical-analyst`, `bid-architect`, `proposal-writer`) and
  `server/formatter/` were deleted on 2026-12-18; branding moved to `engines/proposal/branding.yaml`.
  Full implementation guide: [docs/module2-proposal-generation.md](../module2-proposal-generation.md).
- **Checks added after a live run:** `uncited_claim` (a company-fact sentence with no cited card) and OEM/distributor
  authorisations treated like certifications. In the live run they caught an invented "authorized Dell distributor" claim.
- **API:** `/api/proposal/{rfp_id}/…` (permissions `proposal.read|edit|generate|approve|export`); stage runs are background jobs.
- **UI:** a Proposal panel in the bid workspace (requirements, plan & inputs, sections review, checks & export).
- **Export:** DOCX (PDF only when LibreOffice is installed); blocking issues stop export unless overridden with a recorded reason.
> **Labels:**
> - **[REUSE]** exists and is used as is.
> - **[NEW]** to build.
> - **[REMOVE]** deleted when the new module is live.

---

## 0. Summary

**What we build:** one new engine, `engines/proposal/`. It is a fixed pipeline of small steps with structured JSON between them. The AI is called only where judgement or writing is needed. Plain code does everything that must be exact: ids, privacy, numbers, prices, checks and export. People approve the two decisions that matter, the plan and the final text.

**What it reads:**

1. **The RFP package.** One JSON file per bid, built from the locked Gate 1 RFP text (section 2).
2. **The company knowledge contract.** Module 1's external view: cards, facts and evidence. Plus one new part: approved standard texts (the *content library*) (section 3).
3. **Bid inputs.** Prices, team, timeline and solution choices, entered by the bid team (section 4).

**Retrieval (RAG) uses three stores, each for what it does best** (section 5):

- **RFP index:** what the client asked for.
- **Company index:** what we can prove.
- **Facts register:** yes/no and number questions. These are answered by code, not by search.

**What goes away:** the current proposal-writer, bid-architect, business-analyst and technical-analyst agents, and their stage handlers. The stage names, gates, workspace folders and Module 1 stay.

```
 RFP files ─► Doc reader ─► Gate 1 ─► RFP package ──┐
                                                    ├─► Matrix ─► Plan ─► [Gate 2] ─► Write ─► Check ─► [Gate 3] ─► Export
 Company pack ─► Knowledge build (external) ────────┘   (map)    (brief,   inputs    sections  (code +    review     DOCX/PDF
                                                                  outline)                     AI quote)
```

---

## 1. Design principles: why this shape

| # | Principle | Why | What we deliberately do **not** do |
|---|---|---|---|
| P1 | **Workflow, not agents.** A fixed sequence of functions with typed inputs and outputs. | Proposals are a known process. Fixed steps can be tested, resumed and audited. Agents that "decide what to do next" add cost and unpredictability without better results. | No multi-agent chat or agents grading each other. |
| P2 | **Write by section, not by document.** One AI call per section. | Small prompts mean nothing is truncated and every requirement fits. A section can be regenerated alone, and review works per section. | No "write the whole proposal" call. |
| P3 | **The AI writes words, code owns facts.** | Prices, dates, certificates, project values and names must be exactly right. | The AI never invents or computes a price, date or credential. |
| P4 | **Every company claim cites a card, and code checks it.** | This is the only reliable defence against invented experience. | No trusting the AI's own audit. |
| P5 | **The client document sees only the external view.** | Module 1 already decides what may leave the company. Module 2 must not get around it. | No internal analysis text in drafting prompts. |
| P6 | **Follow the RFP's structure.** | Evaluators score against their own headings and marks. | No fixed blueprint when the RFP prescribes one. |
| P7 | **Missing means ask.** A gap becomes `[INPUT NEEDED: …]` and blocks export. | A visible gap is fixable. A plausible invention can disqualify the bid. | No filler text. |
| P8 | **Files, not a new database.** Per-bid JSON in the workspace folder, behind one small store module. | Matches Gate 1 and Module 1. A bid stays portable, and the existing audit, hashing and snapshot code works unchanged. | No new tables in the MVP (see Q12). |

---

## 2. Input A: RFP information (the RFP package)

### 2.1 Where it comes from
- **Source files:** `workspaces/<rfp_id>/input/` holds the client's PDF, DOCX, XLSX and scans. **[REUSE]**
- **Doc reader:** produces `00_parsed_rfp.md` (verbatim text with `[Page N]` markers) and `00_parsed_structure.json` (sections, tables). Both are **locked at Gate 1 approval**. **[REUSE]**
- **Gate 1:** `01_qualification.json` holds the consolidated eligibility requirements, fact-check verdicts, evaluation criteria with marks, the deadline, the client, and human answers and proof files. **[REUSE]**

### 2.2 The format Module 2 needs: `artifacts/02_rfp_package.json` [NEW]
This file is the **only** way Module 2 reads the RFP. It is built once after Gate 1, and the team can correct it before planning.

```jsonc
{
  "schema": "rfp_package.v1",
  "rfp_id": "…",
  "source": { "files": [{ "name": "RFP.pdf", "sha256": "…", "pages": 84 }], "ground_truth_hash": "…" },

  "tender": {                       // from Gate 1 + extraction; every field has a page citation
    "client": "…", "title": "…", "reference_no": "…",
    "procurement_method": "single_stage_two_envelope",   // enum
    "deadline": "2027-01-20T11:00", "bid_validity_days": 120,
    "bid_security": { "required": true, "amount": "…", "form": "…" },
    "currency": "PKR", "language": "en",
    "citations": { "deadline": "p.3", "bid_security": "p.12" }
  },

  "pages": [ { "page": 1, "text": "…" } ],              // verbatim; used for quote checks and the RFP index

  "sections": [ { "id": "S-4.2", "title": "Scope of Work", "level": 2, "pages": [14, 15], "text": "…" } ],
  "tables":   [ { "id": "T-3", "title": "Bill of Quantities", "pages": [40], "columns": ["…"], "rows": [["…"]] } ],

  "requirements": [ {
    "id": "REQ-007",                  // Gate 1 ids kept; new ones RQ-###
    "type": "technical",              // eligibility | technical | functional | sla | deliverable | staffing |
                                      // financial | submission | format | form | legal | evaluation
    "priority": "mandatory",          // mandatory | desirable | disqualifier
    "text": "Supplier shall provide 24/7 on-site support for 3 years",
    "quote": "The supplier shall provide round the clock…",   // verbatim; must exist in pages[].text
    "pages": [16], "section_id": "S-4.2",
    "marks": null,                    // filled when linked to an evaluation criterion
    "source": "extracted"             // gate1 | extracted | user
  } ],

  "evaluation": [ { "id": "EV-2", "criterion": "Relevant experience", "marks": 30,
                    "sub_criteria": [{ "text": "≥3 similar projects", "marks": 15 }], "pages": [22] } ],

  "submission": {                     // drives the document set and format checks
    "documents": [ { "id": "technical", "title": "Technical Proposal", "envelope": 1 },
                   { "id": "financial", "title": "Financial Proposal", "envelope": 2 } ],
    "prescribed_outline": [ { "document": "technical", "order": 1, "title": "Company Profile", "pages": [25] } ],
    "page_limit": null, "font": null, "copies": 3, "signing": "each page stamped and signed",
    "forms": [ { "id": "F-1", "title": "Bid Form", "pages": [30], "handling": "attach" } ]
  },

  "gate1": { "decision": "GO", "fact_checks": [ "…" ], "human_answers": [ "…" ], "evidence_files": [ "…" ] },
  "warnings": [ "pages 31–40 were scanned beyond the vision budget; text missing" ]
}
```

### 2.3 Rules for this format
- **Quotes are checked.** Every requirement must carry a `quote` that is found word for word, after whitespace normalisation, in `pages[].text`. Requirements whose quote isn't found are dropped and counted, and the count is shown to the user.
- **Locations are kept.** Every `tender.*` field and requirement keeps its page reference, so the compliance matrix can point evaluators to the exact place in the RFP.
- **Fixed lists.** `type`, `priority`, `procurement_method` and `handling` have fixed allowed values, so code can act on them.
- **Corrections are tracked.** The team can add, edit or mark a requirement "not applicable, with a reason". Their edits are saved with `source: "user"`.
- **Schema file.** The format lives in `engines/proposal/schemas/rfp_package.v1.schema.json`, the same approach as Module 1's company pack schema.

---

## 3. Input B: company information (the knowledge contract)

### 3.1 What Module 1 already provides [REUSE]
| Item | How to get it | Shape | Used for |
|---|---|---|---|
| External cards | `knowledge.cards("external")`, `.card(id, "external")` | `{id: "projects:P-012", section, title, fields{…}, evidence_ids[], mode}` | Every company claim in the text |
| Search | `knowledge.search(query, "external", where=…)` | Ranked cards with a relevance floor; returns nothing when nothing fits | Finding supporting cards per requirement |
| Facts | `knowledge.evaluate(criteria, "external")`, `.catalog("external")` | MET / NOT_MET / UNKNOWN with the facts used | Eligibility and compliance statements, and the "unheld certificate" check |
| Profile summary | `knowledge.summary("external")` | Short text | Company overview section |
| Evidence registry | evidence cards + `disclosure.attachable` | Ids, titles and files under `company_data/evidence/` | Annexure list and attachment bundle |
| Privacy scrub | `knowledge.view("external").scrub_text(text)` | Text | Final safety pass on all generated text |

Today the external view contains **67 cards**: 20 public projects, 11 registrations, 5 capability domains, 1 company card and 30 evidence items, plus 57 facts.

### 3.2 Gaps for proposal writing, and the formats we need [NEW, in Module 1's schema]
Gate 1 needs facts. A proposal also needs **approved narrative content** and **professional details**, and the pack doesn't hold these today. Without them the writer will either produce generic text or invent things. Three additions to the company pack schema close the gap. They are optional, admin-approved, and go through the existing intake and suggestions flow, so there is no new pipeline.

**(a) Content library: `content_library[]`.** Approved standard texts the writer may reuse and adapt.
```jsonc
{
  "block_id": "CB-012",
  "title": "Quality assurance methodology",
  "topic": "quality_assurance",          // enum: company_overview | methodology | project_management | quality_assurance |
                                         // information_security | support_and_maintenance | training | risk_management |
                                         // hse | data_protection | transition | warranty | other
  "capability_ids": ["managed_services"],
  "text": "Markdown, 150–800 words, no client names, no prices",
  "sensitivity": "public",               // only public blocks reach the external view
  "evidence_ids": ["E-021"],             // e.g. the ISO 9001 certificate that backs it
  "owner": "Quality team", "approved_at": "2026-11-02", "review_due": "2027-11-02"
}
```

**(b) Proposal-safe personnel: `key_personnel[].proposal_view`.** Personnel are internal-only today. Proposals need roles and experience, never contact or ID data.
```jsonc
"proposal_view": {
  "may_name_in_proposals": true,           // consent flag; false = role only ("Senior Network Engineer")
  "title": "Project Manager",
  "years_experience": 14,
  "qualifications": ["PMP", "BS Electrical Engineering"],
  "certifications": ["CCNP"],
  "summary": "Led 6 government network rollouts…",   // professional only
  "cv_evidence_id": "E-071"
}
```

**(c) Project case-study fields: `projects[].case_study`** (optional). Short write-ups for the strongest public projects.
```jsonc
"case_study": { "challenge": "…", "solution": "…", "outcome": "…", "client_reference_allowed": true }
```

**Privacy rules:**
- Restricted and internal records still never reach the external view.
- Financial figures stay out of the external view. Proposals state verdicts or bands only (for example "average turnover exceeds PKR 500M: audited statements attached as E-0xx"). The actual statements go in as attachments.

### 3.3 What is NOT company knowledge
Prices, the proposed team for *this* bid, the timeline, solution choices and partners for *this* bid are **bid inputs** (section 4). They are saved with the bid. If the user ticks "suggest to company knowledge", they go to the existing admin suggestions queue, the same as Gate 1 answers today.

---

## 4. Input C: bid inputs from the user, `artifacts/03_bid_inputs.json` [NEW]

These are collected at Gate 2 in a form generated from the plan's `inputs_needed` list.

| Field | Format | When required | Used by |
|---|---|---|---|
| `pricing` | `{currency, lines[{boq_ref, item, unit, qty, unit_price, tax_rate}], discounts, notes}`. Totals are computed by code. | Financial document required | Price schedule (rendered by code, never by the AI) |
| `timeline` | `{start, milestones[{name, week_or_date, deliverables[]}]}` | Usually | Brief, work plan, Gantt table |
| `team` | `[{role, person_key?, allocation, responsibilities}]`. `person_key` must exist in `key_personnel`. | RFP asks for staffing | Team section, CV annexures |
| `solution` | `[{requirement_id?, product, oem, model, quantity, notes}]` | Supply or technical bids | Technical compliance, BoQ |
| `partners` | `[{name, role, letter_evidence_id?}]` | Optional | Company section, compliance |
| `commitments` | `{sla[], warranty, support_model}` | RFP asks | Brief → SLA and warranty sections |
| `assumptions`, `deviations` | `[text]` | Optional | Assumptions section, deviations form |
| `answers` | `{input_id: value}` | Per gap | Fills `[INPUT NEEDED]` items |
| `attachments` | Files plus their purpose: bid security, signed forms, OEM letters | Per RFP | Annexure list |

---

## 5. RAG architecture

### 5.1 Three stores, each for one job

```
                    ┌──────────────────────────── per bid ─────────────────────────────┐
 RFP package ──────►│ RFP INDEX   chunks = section/page pieces (≈300–500 tokens)        │──► "what exactly did the client ask / say?"
                    │             metadata: page, section_id, requirement_ids, type      │    (requirement context, quote checks,
                    └──────────────────────────────────────────────────────────────────┘     ad-hoc questions)
                    ┌──────────────────────── shared, versioned (Module 1) ────────────┐
 Company pack ─────►│ COMPANY INDEX  external cards + content-library blocks            │──► "what can we prove / reuse?"
                    │                metadata: section, capability_ids, client.type,    │    (evidence per requirement/section)
                    │                year, value band, topic, evidence_ids              │
                    │ FACTS REGISTER typed facts (yes/no, counts, thresholds, dates)    │──► "do we hold X / is Y ≥ Z?"
                    └──────────────────────────────────────────────────────────────────┘    (answered by code, never by search)
```

- **One search tool.** Both indexes use the existing `server/shared/search.py` `SearchIndex`: keyword (BM25) plus embedding search, fused, then the cross-encoder **reranker** with a **relevance floor**. Module 1 benchmarked this as recall 0.96 and hit@1 0.875, returning nothing when nothing fits. No new vector database or service is needed.
- **The RFP index is per bid.** It is built when the RFP package is built and saved in `workspaces/<id>/artifacts/rfp_index/`. It has a few hundred chunks at most, so in-memory search is fine.
- **The company index is Module 1's external build.** Module 2 adds content-library blocks as a card type in Module 1, so the build, versioning and privacy already apply.
- **Facts are not retrieved by similarity.** "Do we hold ISO 27001 valid on the deadline?" is answered by `evaluate()`, which gives a 0% false-MET rate on the Module 1 benchmark.

### 5.2 How retrieval works for one section
1. **Start from the plan, not a free query.** The approved plan says which requirement ids and evaluation criteria this section answers.
2. **Requirement-driven queries.** For each assigned requirement, build a query from its text and type. Search the company index with **metadata filters** taken from the requirement, for example an experience requirement in the banking sector becomes `where={section: projects, client.type: bank}`.
3. **Facts first.** Requirements that are facts (certifications, counts, thresholds) are evaluated by code. The verdict and the cards it used join the evidence.
4. **Fixed cards from the plan.** Cards the user pinned or removed at Gate 2 are always included or always excluded.
5. **Content library.** Search blocks by `topic` and capability, so methodology and QA sections reuse approved text.
6. **Merge and remove duplicates** by card id, keeping the best score.
7. **Fit the token budget.** Pack evidence in rank order until the budget is reached (default about 3k tokens). A card is never cut mid-way; whole cards are dropped instead.
8. **Save the evidence pack** as `proposal/evidence/<section_id>.json` (card ids, scores and the build signature). This is what was shown to the AI, so citations can be checked and the run repeated later.

### 5.3 Grounding and anti-hallucination, enforced in code
The writer returns structured JSON, not free text:

```jsonc
{ "markdown": "…", 
  "claims": [ { "sentence": "We delivered a 1,200-branch network for a commercial bank.", "cards": ["projects:P-012"] } ],
  "requirements_answered": [ { "id": "REQ-007", "sentence": "…" } ],
  "inputs_needed": [ { "id": "IN-4", "question": "Confirm warranty period", "requirement_id": "REQ-019" } ] }
```

Code then checks the output:

| Check | Result if it fails |
|---|---|
| Every cited card id is in this section's evidence pack, and in the external view | **Blocking** |
| Numbers and dates in a claim appear in its cited cards, the brief or the bid inputs | Warning, with the unsupported number highlighted |
| A certification or registration mentioned anywhere is held according to facts on the deadline | **Blocking** |
| Organisation names are the RFP client, or appear in the cited cards | **Blocking** |
| Each `requirements_answered` sentence exists in the markdown | Otherwise the requirement is counted as not answered |
| Prices appear only in code-rendered price tables | **Blocking** |
| The external privacy scrub (personal data, restricted terms) | Auto-fixed and logged |

### 5.4 Consistency across sections
- The **brief** is approved at Gate 2 and goes into every section prompt. It holds: client and project names, win themes, timeline, team, SLAs, warranty and assumptions.
- After all sections are drafted, a check in code compares durations, team sizes and SLA values across sections with the brief.
- Changing the brief marks the sections that use those fields as **stale**.

### 5.5 Cost (typical 100-page RFP, 12 sections)
| Step | AI calls | Tokens (approx.) |
|---|---|---|
| Requirement extraction (cached per chunk) | 2–3 | 60–90k |
| Plan and brief | 1–2 | 15k |
| Section writing | 12 | 120k |
| Coverage check | 12 | 70k |
| **First full run** | **~28** | **~270k** |
| Regenerate one section | 2 | ~16k |

Models are set per role in `config.yaml` (`llm.models.proposal_extract`, `proposal_writer`, `proposal_check`), not hard-coded.

---

## 6. Architecture

### 6.1 Package layout: lean, one file per job
```
engines/proposal/
  __init__.py          public API (build_package, map_requirements, make_plan, write_sections, check, export)
  config.yaml          budgets, models, templates, banned phrases, check severities (with "Allowed:" comments)
  schemas/             rfp_package.v1, plan.v1, bid_inputs.v1, section.v1 (JSON Schema)
  prompts/             extract.md, plan.md, write.md, coverage.md
  store.py             read/write workspace JSON, versions, hashes (the only file-system access)
  package.py           RFP package: extraction, quote check, merge with Gate 1, RFP index
  mapping.py           requirement → facts + cards + support status
  plan.py              document set, outline, brief, inputs_needed, coverage check
  writer.py            evidence pack + one AI call per section
  checks.py            all checks in 5.3/5.4 + coverage call
  export.py            assemble + DOCX (+ PDF), compliance annex, annexures, manifest
server/api/routes/proposal.py   HTTP API
frontend/src/features/proposal/ screens
```
About 1,500 lines of Python are expected, plus prompts and schemas.

### 6.2 Diagram
```mermaid
flowchart TB
  subgraph Inputs
    GT["Locked RFP text<br/>(Gate 1)"]
    Q1["01_qualification.json"]
    KB["Module 1 knowledge<br/>external cards · facts · content library"]
    UI1(("Bid team"))
  end
  subgraph P["engines/proposal"]
    PK["package.py<br/>RFP package + RFP index"]
    MP["mapping.py<br/>facts + company search"]
    PL["plan.py<br/>outline · brief · inputs"]
    WR["writer.py<br/>evidence pack → 1 AI call / section"]
    CK["checks.py<br/>code checks + quoted coverage"]
    EX["export.py<br/>DOCX / PDF"]
  end
  GT --> PK
  Q1 --> PK
  PK -->|02_rfp_package.json| MP
  KB --> MP
  MP -->|02_matrix.json| PL
  PL -->|03_plan.json| G2{{"Gate 2<br/>approve plan + inputs"}}
  UI1 --> G2
  G2 -->|03_bid_inputs.json| WR
  KB -->|external only| WR
  WR -->|sections/*.json| CK
  CK -->|04_checks.json| G3{{"Gate 3<br/>review · edit · approve"}}
  UI1 --> G3
  G3 --> EX
  EX -->|output/*.docx · *.pdf · manifest| UI1
```

### 6.3 Pipeline integration
- **Kept:** `PipelineStage` values, the 3 gates, `state.json`, events, snapshots and the rollback mechanics. **[REUSE]**
- **Changed:** what each stage does, and the stage labels.

| Stage (unchanged name) | New label | What runs |
|---|---|---|
| `ANALYSIS` (auto) | 2. Requirements | package → mapping → plan draft |
| `MASTER_PLAN` (Gate 2) | 3. Plan & inputs | Human edits the plan, brief and inputs, then approves |
| `DRAFTING` (auto) | 4. Writing | writer → checks |
| `FINAL_REVIEW` (Gate 3) | 5. Review | Per-section edit, regenerate, approve; Gate 3 when clean |
| `COMPLETED` | 6. Export | Export, re-exportable |

- Long steps run as **background jobs** with progress. The HTTP request returns immediately.
- **Removed [REMOVE]:**
  - `_run_analysis`, `_run_master_plan`, `_run_drafting` and `_run_final_review` in `stage_handlers.py`;
  - the four Module 2 agent folders in `agents/`;
  - the OpenClaw paths for these stages;
  - `server/formatter/exporter.py`, whose useful parts move into `export.py`.

---

## 7. End-to-end workflow

| # | Step | Trigger | Input | Processing | AI | Output (workspace) | Human |
|---|---|---|---|---|---|---|---|
| 1 | Build RFP package | Gate 1 approved | Locked RFP text, structure, Gate 1 JSON | Split pages into ≤8k-token chunks. The AI extracts typed requirements, tender facts and submission rules per chunk. Code checks quotes, removes duplicates, merges Gate 1 items and builds the RFP index | Yes (1 call per chunk, cached) | `02_rfp_package.json`, `rfp_index/` | No |
| 2 | Map to company | After 1 | Package + knowledge | Facts evaluated; company search per requirement with filters; status `supported`, `partial`, `gap` or `n/a` | No | `02_matrix.json` | No |
| 3 | Draft plan | After 2 | Matrix + evaluation + submission | Document set from `submission.documents`. Outline from `prescribed_outline`, or from a template in config. The AI proposes the section goals, win themes and brief. Code assigns every mandatory requirement to at least one section and lists `inputs_needed` | Yes (1–2 calls) | `03_plan.json` | No |
| 4 | **Gate 2** | Stage waits | Plan, matrix, inputs form | User edits the outline, pins or removes cards, decides gaps, fills inputs, then approves. Blocked while required inputs are empty, unless deferred with a reason | No | `03_plan.json` (approved), `03_bid_inputs.json` | **Yes** |
| 5 | Write sections | Gate 2 approved | Plan + inputs + external knowledge | Build an evidence pack per section (5.2), then one AI call per section, run in parallel within a limit. Price tables and the compliance matrix are produced by code | Yes (1 per section) | `proposal/sections/<id>.json`, `proposal/evidence/<id>.json` | No |
| 6 | Check | After 5, and after every edit | Sections + package + brief + inputs | Code checks (5.3, 5.4). A coverage call returns the answering sentence per requirement, and code verifies it | Partly | `04_checks.json` | No |
| 7 | **Review** | Stage waits | Sections + checks | Edit (new version, re-check), regenerate with an instruction, approve | Only on regenerate | Section history | **Yes** |
| 8 | **Gate 3** | User approves | All sections approved; nothing blocking, or an override with a reason | Gate audit entry | No | `state.json` | **Yes** |
| 9 | Export | User | Approved sections + plan + inputs + branding | Assemble each document, add a TOC, numbering, compliance annex and annexure list; strip all internal markers; DOCX, optional PDF; optional zip of attachable evidence | No | `output/*`, `output/manifest.json` | Download |

**Each step reads only files written by earlier steps**, so any step can be re-run alone. Rolling back a gate keeps human-edited sections unless the user chooses to regenerate them.

---

## 8. Data model (JSON files in the workspace, Pydantic models in code)

| Entity | File | Key fields | Links |
|---|---|---|---|
| RFP package | `artifacts/02_rfp_package.json` | Section 2.2 | — |
| Requirement-capability map | `artifacts/02_matrix.json` | `requirement_id, support, fact_verdicts[], cards[{id, score}], evidence_ids[], note` | → requirement |
| Plan | `artifacts/03_plan.json` | `documents[]`, `sections[{id, document, order, title, goal, requirement_ids[], evaluation_ids[], pinned_cards[], excluded_cards[], word_limit, kind: written\|price_table\|compliance_table\|form}]`, `brief{…}`, `inputs_needed[]`, `approved_by`, `approved_at` | → requirements, sections |
| Bid inputs | `artifacts/03_bid_inputs.json` | Section 4 | — |
| Section | `proposal/sections/<id>.json` | `markdown, claims[], requirements_answered[], inputs_needed[], state: draft\|edited\|approved\|stale, version, generation{model, prompt_hash, tokens, evidence_pack}` | → plan section |
| Section history | `proposal/sections/<id>.history.jsonl` | `version, markdown, author, reason, at` | → section |
| Evidence pack | `proposal/evidence/<id>.json` | `cards[{id, score}], facts[], build_signature` | → section |
| Check results | `artifacts/04_checks.json` | `[{id, section_id?, requirement_id?, rule, severity, message, detail}]` | → section, requirement |
| Export record | `output/manifest.json` | `documents[{id, format, file, sha256}], section_versions{}, overrides[], knowledge_build, at` | → plan |
| Gate audit, events, hashes | existing files | — | **[REUSE]** |

All writes go through `store.py`: atomic replace, a version check (409 on conflict), and hash registration with the existing `StateManager`.

---

## 9. Prompts

The prompts are short, have one job each, and live in `engines/proposal/prompts/`. Their hash is recorded with every output.

- **`extract.md`:** "From this RFP chunk, list obligations, criteria, forms and submission rules. Quote each verbatim with its page. JSON only." Fixed lists of types and priorities. RFP text is wrapped in `<untrusted_rfp>` tags, the existing defence against instructions hidden in the RFP.
- **`plan.md`:** given the matrix summary, evaluation marks and the prescribed outline, propose section goals, a requirement assignment, three to five win themes grounded in supported requirements, and *proposed* brief values marked for the user to confirm.
- **`write.md`:**
  - Rules: use only the facts in the evidence block; cite card ids per claim; write `[INPUT NEEDED: …]` for anything missing; no prices; no superlatives; follow the brief; answer every assigned requirement explicitly, using the RFP's own wording for headings.
  - Input: section goal, the full text of its requirements, the evidence pack, the brief, relevant inputs and the titles of neighbouring sections.
- **`coverage.md`:** "For each requirement, return the sentence of this section that answers it, or null." Code verifies the sentence exists.

---

## 10. Frontend

| Screen | Contents |
|---|---|
| **Requirements** (stage 2) | Compliance matrix: type, priority, page, marks and support status, with filters. A side panel shows the RFP quote, matched cards and facts. Actions: mark N/A, edit, add a missing requirement |
| **Plan & inputs** (Gate 2) | Outline editor (drag to reorder, rename, move requirements, pin or remove evidence); brief editor; inputs form generated from `inputs_needed` (pricing grid with totals computed live, timeline, team picker from `key_personnel`); gap decisions; Approve Gate 2 |
| **Writing progress** | Per-section status during the background job |
| **Review** (Gate 3) | Left: sections with state and issue counts. Centre: Markdown editor with preview; hovering a citation shows the card. Right: requirements answered, issues, history. Actions: Save, Regenerate with an instruction, Approve |
| **Checks** | All blocking issues and warnings; click to jump to the section |
| **Export** | Pick documents and format, include annexures; blocking items with an override and reason; downloads |

These build on the existing workspace shell, stage bar and styles. The editor is a textarea with preview: no new dependency, since Markdown is the storage format.

---

## 11. API: `/api/proposal/{rfp_id}`

Every route checks `require_permission(...)` with new actions in `permissions.yaml`: `proposal.read`, `.edit`, `.generate`, `.approve` and `.export`.

| Route | Purpose |
|---|---|
| `GET /` | Overview: stage, documents, section states, issue counts, current job |
| `GET /package` · `PATCH /package/requirements/{id}` · `POST /package/requirements` | Read and correct the RFP package |
| `GET /matrix` | Compliance matrix with mapping |
| `GET /plan` · `PUT /plan` | Plan and brief (Gate 2) |
| `GET /inputs` · `PUT /inputs` | Bid inputs; returns remaining `inputs_needed` |
| `POST /run` | `{step: package\|plan\|write\|check, sections?}` starts a job; returns `{job_id}` |
| `GET /jobs/{job_id}` | `{status, done, total, errors}` |
| `GET /sections/{id}` · `PUT /sections/{id}` · `POST /sections/{id}/regenerate` · `POST /sections/{id}/approve` | Section review |
| `GET /checks` | Check results |
| `POST /export` | `{documents, format: docx\|pdf, include_annexures, override_reason?}` |

Gate approval stays on the existing `/api/gates/{id}/advance`. It gets new preconditions (Gate 2: plan approved and inputs complete; Gate 3: sections approved and nothing blocking) and a user permission check.

**Dependencies:** nothing new for the MVP; python-docx, the Groq client, FastAPI, numpy and the search models already exist. PDF would add LibreOffice (an external free install) or be skipped (Q3).

---

## 12. Roadmap

| Phase | Delivers | Tests and acceptance | Days |
|---|---|---|---|
| **M0 Company data for proposals** | Module 1 schema additions: content library, personnel `proposal_view`, project `case_study`; card types; intake forms already generic | Schema validation; privacy tests (no contact data or internal blocks externally) | 1.5 |
| **M1 RFP package** | `package.py`, schema, RFP index, requirements screen | On 2 real RFPs: ≥ 90% of hand-labelled mandatory requirements found; 0 unverified quotes kept | 3 |
| **M2 Mapping + plan + Gate 2** | `mapping.py`, `plan.py`, inputs form, Gate 2 precondition | Every mandatory requirement assigned; prescribed outline followed on a real RFP; Gate 2 blocked without required inputs | 3.5 |
| **M3 Writer + checks** | `writer.py`, `checks.py`, jobs, progress UI | Fake-AI tests: invented certificate, unknown card and AI-written price all blocked; live run on one bid | 4 |
| **M4 Review + Gate 3** | Section edit, regenerate, approve, history, checks screen | Edit re-checks only that section; Gate 3 refuses with blocking issues unless overridden and audited | 3 |
| **M5 Export** | `export.py`: DOCX with template, TOC, numbering, price tables, compliance annex, annexures, manifest; optional PDF | No internal markers, card ids or `[INPUT NEEDED]` in the output; structure tests | 2 |
| **M6 Remove old + benchmark** | Delete the old agents and handlers; proposal benchmark (coverage %, unsupported claims = 0, tokens, time) on 2–3 real bids | Benchmark results written into this document | 1.5 |

**MVP total: about 18.5 dev days.** M0 can start in parallel with the Business Dept collecting content-library text.

---

## 13. Risks

| Risk | Mitigation |
|---|---|
| Scanned pages beyond the vision budget mean missing requirements | Package `warnings`; per-bid budget increase; manual requirement add |
| Content library is empty, so text is generic | Writer still grounded in cards; health report shows "no QA block"; M0 lists the 10 most-needed blocks for the Business Dept |
| Thin public evidence (20 public projects) | Q2 decision on internal projects; `[INPUT NEEDED]` instead of invention |
| The AI invents claims | External-only evidence packs, claim→card citations, checks in code (5.3) |
| Internal data leaks | External view only; scrub; export strips markers; leak tests on real data, as in Module 1 |
| Pricing mistakes | Prices are user inputs; totals and tables rendered by code |
| Groq limits, long runs | Background jobs, per-section retries, concurrency limit, chunk cache |
| Instructions hidden in the RFP text | `<untrusted_rfp>` wrapping; checks in code regardless of AI output |
| DOCX fidelity for complex forms | Master template; RFP forms as attachments in the MVP |
| Two people editing one section | Version check on save (409); full collaboration only if Q12 |

---

## 14. Open questions: decisions needed from you

1. **Pricing source:** enter prices in a BoQ grid, upload an Excel price schedule, or both? May internal rate cards be shown to staff as suggestions? They would never go to the AI.
2. **Experience evidence:** only the 20 public projects may appear today. Should internal projects marked `attachable` be allowed in proposals without their values?
3. **PDF:** required? It needs LibreOffice installed; otherwise the output is DOCX only.
4. **Document set:** follow the RFP (separate technical and financial proposals when prescribed), with a single proposal as the fallback?
5. **Content library:** who writes the first standard texts (methodology, QA, security, support)? The Business Dept, or should the AI draft them from existing material for admin approval?
6. **Personnel in proposals:** may key staff be named (with consent per person), or roles only?
7. **Permissions:** admin only for Module 2 for now, or a `bid_writer` role?
8. **Branding:** is there a company master Word template (styles, header and footer, logo)?
9. **RFP forms** (bid form, affidavits, integrity pact): attachments filled by hand in the MVP, or auto-filled from company data later?
10. **Language:** English only?
11. **Annexures:** zip the attachable evidence files with the proposal, or only list them?
12. **Users:** will several people edit one proposal at once? If yes, add comments and database storage in M4.
13. **Past proposals:** are previously submitted proposals available? They could seed the content library, after admin approval.
