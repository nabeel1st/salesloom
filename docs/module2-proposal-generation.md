# Module 2: Proposal Generation — how it is implemented

**Audience:** developers who maintain or extend the bid engine.
**Code:** `engines/proposal/` (engine), `server/api/routes/proposal.py` (API),
`frontend/src/features/bids/ProposalPanel.tsx` (UI), `tests/test_proposal.py` (tests).
**Design history:** [docs/plans/module2-proposal-generation.md](plans/module2-proposal-generation.md).

---

## 1. What Module 2 does

After a bid passes **Gate 1** (Go/No-Go, Module 1), Module 2 turns the locked RFP text and the company knowledge into a
client-ready proposal (`.docx`). It runs as **pipeline stages 2–5** of the existing bid workflow:

```
Gate 1 approved (RFP text locked)
   │
   ▼
Stage 2  ANALYSIS      proposal.prepare        RFP package → RFP index → requirement mapping → plan draft   (auto-advances)
Stage 3  MASTER_PLAN   Gate 2                  people edit the plan and enter bid inputs (prices etc.)      (human gate)
Stage 4  DRAFTING      proposal.draft          write every section → build price/compliance tables → checks (auto-advances)
Stage 5  FINAL_REVIEW  Gate 3                  people edit / regenerate / approve sections                  (human gate)
         COMPLETED     export                  .docx per proposal document + manifest
```

It is a **workflow, not a group of agents**: a fixed sequence of small steps with JSON files between them. The AI
is called only for reading the RFP, proposing the plan, and writing prose. Code does everything that has to be
exact: ids, quotes, privacy, numbers, prices, tables, checks and export.

### Three rules the whole design enforces

1. **Requirements must come from the RFP.** An extracted requirement whose exact quote cannot be found in the RFP
   text is dropped.
2. **Company facts must come from the company knowledge EXTERNAL view.** That is what the company allows clients to
   see (Module 1, `engines/knowledge`). Internal or restricted data is never read. Every company-fact sentence must
   cite a card, and checks block or flag anything uncited or unknown. Where there is no evidence, the writer
   produces *recommended text* (future tense, "We will …"), flagged for review.
3. **Prices come only from the bid team.** Prices are never sent to the AI. The price schedule is built by code
   from the bid inputs.

Module 1 (`engines/knowledge`, `engines/qualifier`) was not changed.

---

## 2. Files

### Engine (`engines/proposal/`)

| File | Step | Responsibility |
|---|---|---|
| `__init__.py` | — | Public API: `prepare`, `approve_plan`, `draft`, `edit_section`, `regenerate_section`, `approve_section`, `gate_problems`, `overview`, `load_knowledge` |
| `store.py` | — | `Store` (reads/writes the bid's `proposal/` files atomically, section versions + history), `Ai` (JSON-only AI calls, retries, token totals, parallel map), text helpers |
| `package.py` | 1 | Builds `rfp_package.json` from the locked RFP text |
| `retrieval.py` | 2 | Per-bid RFP search index; company-card search on the external view; evidence packing |
| `mapping.py` | 3 | Requirement → company support (`matrix.json`) |
| `plan.py` | 4–5 | Document set, outline, AI plan, requirement assignment, inputs needed, plan edits, bid inputs |
| `writer.py` | 6 | Writes sections with the AI; builds the price schedule and compliance matrix in code |
| `checks.py` | 7 | All grounding / privacy / completeness checks (`checks.json`) |
| `export.py` | 9 | `.docx` (and optional `.pdf`) rendering and the export manifest |
| `config.yaml` | — | Every tunable setting, each with its allowed values |
| `branding.yaml` | — | Company name, colours, font, Word template (edited from Settings → Templates) |
| `prompts/*.md` | — | The four system prompts: `extract`, `plan`, `write`, `coverage` |

### Files written per bid (`workspaces/<rfp_id>/`)

| Path | Written by | Content |
|---|---|---|
| `proposal/rfp_package.json` | step 1 | Tender facts, RFP pages, typed requirements with quotes and pages, evaluation criteria, submission rules |
| `proposal/cache/extract_<hash>.json` | step 1 | Cached AI extraction per RFP chunk (re-runs cost nothing) |
| `proposal/rfp_index/` | step 2 | Search index over RFP passages |
| `proposal/matrix.json` | step 3 | Support level and candidate company cards per requirement |
| `proposal/plan.json` | step 4 | Documents, sections (goal, requirements, pinned/excluded cards, word limit), win themes, brief, inputs needed, approval |
| `proposal/bid_inputs.json` | step 4/5 | Prices, timeline, team, solution, commitments, assumptions, answers, deferrals |
| `proposal/sections/<id>.json` | step 6/8 | Current section: markdown, claims, answered requirements, recommended sentences, evidence, state, version |
| `proposal/sections/<id>.history.jsonl` | step 6/8 | Every saved version with author and reason |
| `proposal/checks.json` | step 7 | Issues (rule, severity, message, section, requirement), counts, coverage |
| `artifacts/02_compliance_matrix.md`, `03_proposal_plan.md`, `04_checks.md` | 3, 4, 7 | Readable copies shown in the Deliverables view |
| `output/<Document>.docx`, `output/manifest.json` | step 9 | Exported proposal files and the export record |

---

## 3. Inputs

| Input | Source | Format | Used for |
|---|---|---|---|
| Locked RFP text | Gate 1 approval writes `artifacts/00_parsed_rfp.md` | Markdown with `### [Page N]` markers (`## [Document k: name]` for multi-file bids); the Gate 1 addendum follows `## Gate 1 Human Clarifications & Verified Proofs` | Requirements, quotes, RFP excerpts, number/price checks |
| Gate 1 result | `artifacts/01_qualification.json` | Requirements (`req_id`, category, priority, text, citation, GREEN/YELLOW/RED), opportunity snapshot, evaluation criteria | Seed requirements and their support status, tender facts, evaluation criteria |
| Company knowledge | `engines.knowledge.current_knowledge()` (Module 1 build) | External-view cards (`company`, `projects:*`, `registrations:*`, `capabilities.domains`, `evidence:*`), company summary, `scrub_text` | Evidence for sections, plan context, certification checks, annexure list, company name |
| Bid inputs | Entered at Gate 2 (Proposal panel → Plan & inputs) | `bid_inputs.json` (see §5) | Price schedule; timeline, team, solution and commitments given to the writer |

If the company knowledge has not been built, `load_knowledge()` returns `None`. The engine still runs, and every
section becomes recommended text.

---

## 4. Stage 2: preparing requirements and the plan (`proposal.prepare`)

**Trigger:** after Gate 1 the bid is at `ANALYSIS`. The user clicks **Run** in the bid workspace. The UI calls
`POST /api/proposal/{rfp_id}/run`, which starts a background job. The job calls
`OrchestratorRunner.run_stage` → `STAGE_HANDLERS[ANALYSIS]` → `proposal.prepare(workspace, knowledge, ai)`.
`prepare` runs steps 1–4 in order, then the runner auto-advances the bid to `MASTER_PLAN`.

### Step 1: RFP package (`package.build_package`)

1. **Load** `00_parsed_rfp.md`; refuses (`ProposalNotReady`) if Gate 1 has not locked it. Loads `01_qualification.json`.
2. **Split into pages** (`split_pages`). Each `[Page N]` / `[Sheet …]` marker starts a page labelled `p.N`. Multi-document
   bids are labelled `<doc name> p.N`. Text before the first page marker is merged into that page. The Gate 1 addendum
   is kept separately as `gate1_notes`.
3. **Chunk** pages into ≈`extract.chunk_tokens` (9,000 tokens, ≈36k characters) per AI call (`chunk_pages`). An
   oversized page is split.
4. **Extract with the AI**, one call per chunk, run in parallel (`llm.concurrency`).
   - Prompt: `prompts/extract.md`. The RFP is wrapped in `<rfp><page label=…>` and marked untrusted, so instructions
     inside the RFP are ignored.
   - Returns `requirements[{type, priority, text, quote, page}]`, `documents`, `outline` and `forms`.
   - Results are cached by a hash of model + prompt + chunk.
5. **Verify every quote** (`find_quote`). The quote is normalised (lower-case letters and digits only) and must
   appear inside a page's normalised text, preferring the page the AI named. Quotes shorter than
   `min_quote_chars` (12), and requirements whose quote is not found, are **dropped and counted**.
6. **Merge with Gate 1.** Gate 1 requirements are kept as they are (`source: gate1`, with their GREEN/YELLOW/RED
   status). Their category is mapped to a type: statutory → eligibility, commercial → financial, and so on. An
   extracted requirement whose words overlap a Gate 1 requirement by ≥ `gate1_overlap` (0.6) is dropped as a
   duplicate.
7. **Remove duplicates** among extracted requirements (overlap ≥ `duplicate_similarity` 0.8 merges their page lists),
   then number them `RQ-001…`. Unknown types become `technical`; priority is `mandatory | desirable | disqualifier`.
8. **Write** `rfp_package.json`:
   - `schema`, `built_at`, `source_hash`;
   - `tender` (title, client, deadline, Gate 1 decision, snapshot facts such as submission method and bid security);
   - `pages`, `requirements`, `evaluation` (criterion, marks, pages, fit);
   - `submission` (documents/envelopes, prescribed outline, forms), `gate1_notes`;
   - `stats` (pages, chunks, Gate 1 count, extracted count, dropped unverified quotes).

### Step 2: RFP index (`retrieval.build_rfp_index`)

Each page is cut into passages of `retrieval.rfp_chunk_chars` (1,600 characters) and indexed with
`server.shared.search.SearchIndex`. This is the same hybrid keyword + vector search Module 1 uses, with the same
settings. Saved to `proposal/rfp_index/`. Step 6 uses it to give each section the most relevant RFP passages.

### Step 3: requirement mapping (`mapping.map_requirements`). No AI.

For each requirement:

| Condition | `support` |
|---|---|
| Marked not applicable | `n/a` |
| Type in `bid_action_types` (financial, submission, format, form) | `bid_action`: the bid team handles it (prices, forms, envelopes) |
| Gate 1 status GREEN / YELLOW / RED | `supported` / `partial` / `gap` |
| Otherwise: company cards found by search on the external view | `partial` |
| Otherwise | `gap` |

It also stores the top `cards_per_requirement` (3) external cards found by search for each requirement. Writes
`matrix.json` and `artifacts/02_compliance_matrix.md`.

### Step 4: plan draft (`plan.make_plan`)

1. **Document set** (`_document_set`). If the RFP lists both a technical and a financial document, or the tender says
   "two envelope", there are two documents: `technical` and `financial`. Otherwise there is one `single` document.
2. **Outline** (`_outline`). If the RFP prescribes ≥ 3 sections for a document, those titles are used (plus the
   template's code-built sections). Otherwise the template in `config.yaml → templates` is used: the company's
   standard 21-section technical proposal (Executive Summary … Compliance Matrix, Annexures, Diagram Pack), taken
   from a real submitted proposal; the single-document template adds the price schedule. Section ids are
   `T01…`, `F01…`, `S01…`. Kinds:
   - `written`: written by the AI;
   - `compliance_table` and `price_table`: built by code, never by the AI.
3. **AI plan.** Prompt `prompts/plan.md`, given the tender, the fixed outline, the requirements (excluding
   `n/a` and `bid_action`) with their support, the evaluation criteria and the company **external** summary. It
   returns:
   - a goal and requirement ids per section;
   - win themes;
   - a brief (summary, timeline, team, service levels, warranty, assumptions, deviations from the RFP, annexures).

   Code keeps only valid requirement ids. The AI cannot add or rename sections.

   Generation is **automatic**: the plan decides everything with a recommended approach and asks the bid team
   nothing up front; they review the draft and ask for changes afterwards. Missing company details become
   `[Bracketed]` placeholders in the text (`[Name]`, `[Location]`, …), listed in the section's `inputs_needed`.
   Proofs are never pasted into the text: they are referenced as annexures attached separately. `prompts/write.md`
   also describes what each of the 21 standard sections contains (conventions table, requirement → commitment
   tables, Commitment vs Benchmark, risk register, assumptions and dependencies, commercial structure without prices).
4. **Leftover assignment** (`_assign_leftovers`). Every mandatory requirement that a written section can answer and
   the AI did not place goes to the section whose title and goal share the most words with it. If none share any
   words, it goes to the first "Solution" section.
5. **Inputs needed** (`_inputs_needed`), none of them required, so nothing blocks the automatic draft:
   - **Pricing:** when there is a price table. An empty price schedule still blocks export.
   - **Optional inputs:** timeline; team (if staffing requirements exist); solution (if technical requirements
     exist); commitments (if SLA requirements exist).
   - **One `answer:<req>` per mandatory gap:** "No company evidence found. How will we meet …".
6. **Write** `plan.json` (`approved: false`), create an empty `bid_inputs.json` if none exists, and write
   `artifacts/03_proposal_plan.md`.

---

## 5. Stage 3: Gate 2, plan and inputs (human)

The bid is at `MASTER_PLAN`. In **Proposal → Plan & inputs**, people can:

| Action | API | Engine | Effect |
|---|---|---|---|
| Edit section titles, goals, requirement ids, word limits; win themes; brief | `PUT /plan` | `update_plan` | Validated (known requirement ids, valid kind and document). The plan becomes **un-approved**. A brief change marks already-written sections `stale` |
| Add a missed requirement / mark one not applicable (with a reason) | `POST /requirements`, `PATCH /requirements/{id}` | `add_requirement`, `update_requirement` | Saved in `rfp_package.json` (`source: user` / `not_applicable`) |
| Enter bid inputs | `PUT /inputs` | `save_inputs` | Price lines validated (item text required; qty, unit price and tax must be numbers). If checks already exist they re-run, which rebuilds the price schedule |
| Re-make the plan | **Run** at Gate 2 | `make_plan` | New draft from the current requirements; bid inputs are kept |

`bid_inputs.json` shape:

```json
{
  "pricing": {"currency": "PKR", "lines": [{"item": "", "unit": "", "qty": 0, "unit_price": 0, "tax_rate": 0}], "notes": ""},
  "timeline": {"start": "", "milestones": []},
  "team": [], "solution": [],
  "commitments": {"sla": "", "warranty": "", "support_model": ""},
  "assumptions": [], "deviations": [],
  "answers": {"<requirement id>": "how we will meet it"},
  "deferred": {"<input id>": "reason it is deferred"}
}
```

**Automatic by default.** With `auto_write: true` in `engines/proposal/config.yaml`, the `ANALYSIS` run approves the
recommended plan itself (`advance_gate`, actor `system`, audit note "Recommended plan approved automatically") and
continues straight into `DRAFTING`, so one run goes from the RFP to a written proposal at `FINAL_REVIEW`. People
change the draft afterwards (edit, rewrite with an instruction, or roll back to `MASTER_PLAN` to change the plan).
Set `auto_write: false` to stop here for a human approval instead.

**Approving Gate 2** (`Approve & Advance` → `POST /api/gates/{id}/advance`):

1. A signed-in user with `proposal.approve` permission is required.
2. `BidPipeline` asks `gate_problems(MASTER_PLAN)`. Every **required** input must be filled or deferred with a
   reason. Today no input is required (prices are checked at export instead).
3. It calls `approve_plan(force=True)`, which records who approved and when.
4. It moves the bid to `DRAFTING`.

---

## 6. Stage 4: writing (`proposal.draft` → `writer.write_sections` + `checks.run_checks`)

**Trigger:** **Run** at `DRAFTING` (background job). It refuses to run if the plan is not approved.

**Which sections:**
- A normal run writes every `written` section that a person has not edited or approved.
- Regeneration writes exactly the requested section, with an optional reviewer instruction.

Sections are written in parallel.

**Per written section:**

1. **Evidence pack** (`_evidence`), all from the **external** view:
   1. cards the planner pinned;
   2. the matrix cards of the section's requirements;
   3. a new search per requirement (`cards_per_requirement`);
   4. a search on the section's title and goal (`cards_per_section`);
   5. minus excluded cards.

   `pack_evidence` keeps pinned cards first, then the best-scored, whole cards only, within
   `retrieval.evidence_tokens` (3,000).
2. **RFP excerpts:** the top `rfp_excerpts` (3) passages from the RFP index for the section title and goal.
3. **Prompt** (`prompts/write.md` + `_section_prompt`). It contains:
   - the section (title, document, goal, word limit);
   - the brief and win themes;
   - the requirements to answer, with their RFP quotes;
   - the company evidence `[card id] text`;
   - the bid inputs **without pricing and deferrals**;
   - the RFP excerpts (marked untrusted), the other section titles, and any reviewer instruction.
4. **AI output (JSON)**:
   - `markdown`;
   - `claims[{sentence, cards}]`: each company-fact sentence and the cards supporting it;
   - `requirements_answered[{id, sentence}]`;
   - `recommended[]`: sentences written without company evidence;
   - `inputs_needed[]`: `[INPUT NEEDED: …]` markers for values only the bid team can give.
5. **Privacy scrub.** The markdown is passed through `knowledge.view("external").scrub_text`, Module 1's filter that
   removes any internal or restricted value that slipped through.
6. **Save** as version n+1 with state `draft`. The record includes the evidence used and `generation` (model, time,
   instruction, prompt hash).

**Code-built sections** (`refresh_code_sections`):

- **Price schedule** (`price_table`):
  - one row per line: qty × unit price = amount, tax = amount × rate, total;
  - a grand total and the currency;
  - `[INPUT NEEDED: price schedule]` when there are no lines.
- **Compliance matrix** (`compliance_table`). One row per applicable requirement:

  | Situation | Status | Response |
  |---|---|---|
  | A written section answered it | Complied | "See <section>" |
  | `bid_action` | Complied | "Provided with the bid submission documents" |
  | `supported` | Complied | "Supporting documents attached" |
  | Otherwise | To be confirmed | `[INPUT NEEDED: confirm compliance with RQ-x]` |

- **When they are rebuilt:** after every write and every check run. A section a person edited is never overwritten
  (its `edited` flag survives approval). Unchanged content is not re-saved, so an approved table stays approved
  until its inputs change.

Then the checks run (step 7) and the runner auto-advances to `FINAL_REVIEW`.

---

## 7. Checks (`checks.run_checks`)

Run after writing, after every edit or regeneration, when bid inputs change, on **Run** at Gate 3, and before
every export. Severities are configurable in `config.yaml → checks.severity`.

| Rule | Default | How it is detected |
|---|---|---|
| `unknown_card` | blocking | A claim cites a card that `knowledge.card(id, "external")` does not return: an invented id, or an internal/restricted card |
| `unheld_certification` | blocking (warning if the RFP asks for it) | A mention matching `certification_patterns` (ISO nnnn, CMMI, PCI DSS, SOC 1/2, Tier III/IV, "authorized … distributor/partner/reseller/dealer") that is not in the company's external text. If the RFP itself mentions it, it is a warning: "do not claim it unless the bid team confirms" |
| `uncited_claim` | warning | A sentence starting like a company fact (`claim_patterns`: "we are certified/registered/authorized…", "we hold…", "we have completed…", "we delivered…") that is not one of the section's cited claims. Recommended text does not exempt it, because recommended text must be future tense |
| `price_in_text` | blocking | A money amount (PKR/Rs/USD/$/€/£…) in written text whose digits are not in the bid inputs or the RFP |
| `input_needed` | blocking | Any unresolved `[INPUT NEEDED: …]`, including in the code-built tables |
| `unsupported_number` | warning | A number of 2+ digits not found in the inputs, brief, RFP, cited cards or the section's evidence (certification names and money are excluded) |
| `uncovered_mandatory` | warning | A mandatory requirement assigned to a written section whose answering sentence is not actually present in that section's text |
| `stale` | warning | The brief changed after the section was written |
| `not_written` | blocking | A planned written section has no text |
| `word_limit`, `banned_phrase` | warning | Over the section's word limit; "world-class", "industry-leading", … |
| `recommended_text` | info | The section contains recommended (unevidenced) sentences to review |

**Coverage.** After a person edits a section, the AI (`prompts/coverage.md`) is asked which requirements the new
text answers, and code keeps only the sentences that really exist in the text. This is stored without creating a
new version, so an editor's open copy stays valid. Without a Groq key the edit is still saved and checked; only
this re-check is skipped.

**Output:** `checks.json` `{checked_at, counts{blocking, warning, info}, issues[], coverage{mandatory_assigned,
covered}}` and `artifacts/04_checks.md`.

---

## 8. Stage 5: Gate 3, review (human)

The bid is at `FINAL_REVIEW`. In **Proposal → Sections** each section shows its text, its issues, a recommended-text
note and its version history.

| Action | API | Behaviour |
|---|---|---|
| Edit | `PUT /sections/{id}` `{markdown, base_version}` | Refused with **409** if the section changed since it was loaded (`base_version` mismatch). Saved as a new version, state `edited`, flag `edited: true` (never overwritten by later runs). Checks re-run |
| Regenerate | `POST /sections/{id}/regenerate` `{instruction}` | Rewrites only that section with the reviewer's instruction added to the prompt; state `draft` |
| Approve | `POST /sections/{id}/approve` | Refused while the section has a blocking issue |
| Re-check | **Run** at Gate 3 | Re-runs all checks |

**Approving Gate 3** needs `proposal.approve`. `gate_problems(FINAL_REVIEW)` requires:
- every planned section written and approved;
- zero blocking issues.

The bid then moves to `COMPLETED`. To change the plan later, roll back to Gate 2. Sections people edited are kept.

---

## 9. Export (`export.export_proposal`)

**Trigger:** **Export .docx** in Proposal → Checks & export (`POST /api/proposal/{id}/export`), or the workspace
side panel (`POST /api/deliverables/{id}/export`). Both need `proposal.export`. Export is refused before stage 4.

1. **Checks run again.** If any blocking issue remains, export fails with **409** and the issue list. The UI then
   offers *Export with override*, which requires a reason; the reason is recorded.
2. **Branding** comes from `engines/proposal/branding.yaml`:
   - Word template (if the file exists);
   - primary colour (titles), accent colour (sub-headings), font, body size;
   - cover page on/off.

   The company name comes from the external `company` card, falling back to `branding.company_name`.
3. **One file per document** in plan order (`Technical_Proposal.docx`, `Financial_Proposal.docx`, or
   `Proposal.docx`):
   - title and cover page (project, "Submitted to", "Submitted by");
   - a contents field (Word fills it in on open);
   - numbered sections rendered from markdown (headings, bullets, numbers, tables, quotes);
   - `[INPUT NEEDED]` shown in bold red;
   - page numbers.
4. **Clean.** Any bracketed card id (`[projects:P-001]`) is stripped, so internal markers never reach the client.
5. **Annexures** (non-financial documents): the supporting documents behind the cited cards, external evidence only.
6. **PDF** too, if `export.formats` includes `pdf` and LibreOffice (`soffice`) is installed; otherwise a warning.
7. **Manifest** `output/manifest.json`:
   - `exported_at`, `actor`;
   - `files[{document, format, file, sha256, size_bytes}]`;
   - `section_versions`;
   - `override_reason`, `blocking_overridden`;
   - `knowledge_build`, `warnings`.

Files download through `GET /api/deliverables/{id}/download/{file}`.

---

## 10. How privacy and grounding are guaranteed

| Risk | Control (code, not prompt) |
|---|---|
| Internal / restricted company data reaches the AI or the client | Retrieval, planning, writing, checks and export only ever call the knowledge **external** profile (`retrieval.PROFILE`); written text is scrubbed with `scrub_text`; `unknown_card` blocks citing anything outside the external view |
| Prices leak to the AI or are invented | `pricing` and `deferred` are removed from the writer prompt; tables are computed in code; `price_in_text` blocks AI-typed amounts |
| Invented requirements | Quotes must exist verbatim (normalised) in the RFP; otherwise dropped |
| Invented credentials or experience | `unheld_certification`, `uncited_claim`, `unknown_card`, `unsupported_number`; the writer is told to emit `[INPUT NEEDED]` for unheld statuses |
| Prompt injection inside the RFP | RFP text is wrapped in `<rfp>` and declared untrusted in every prompt |
| Lost human work | Section versions + history; `base_version` conflict detection; edited sections are never overwritten by runs |
| Unreviewed shortcuts | Blocking issues stop section approval, Gate 3 and export; overrides need a recorded reason |

Tested by `test_prompts_never_carry_internal_or_restricted_company_data`. Using a synthetic pack, it shows the
restricted client name, an internal client, internal rate-card figures, internal revenue, staff names and the
entered prices never appear in any AI prompt.

---

## 11. AI usage

All calls go through `store.Ai` → `server.llm.groq_client.GroqClient` in JSON mode. The model for each step is set in
`config.yaml → models`; `null` falls back to `llm.models.deep_drafting` (`openai/gpt-oss-120b`). Invalid JSON is
retried `json_retries` times. Token use is added to the stage record.

| Step | Prompt | Calls | Max output tokens |
|---|---|---|---|
| Extract requirements | `extract.md` | 1 per RFP chunk (cached) | 8,000 |
| Plan | `plan.md` | 1 | 6,000 |
| Write | `write.md` | 1 per written section | 5,000 |
| Coverage after edits | `coverage.md` | 1 per edited section | 2,000 |

**Live run** (copy of the ZTBL Dell upgrade tender, 73 pages, real company knowledge, 2026-12-18):
- **Stage 2:** 94 s, 5 calls, 64k tokens. 80 requirements (25 from Gate 1, 55 extracted, 14 dropped as unverified);
  two documents, 14 sections.
- **Stage 4:** 35 s, 12 calls, 64k tokens (129k in total).
- **Export:** two `.docx` files.

---

## 12. API (`/api/proposal/{rfp_id}`)

Every route needs a signed-in user whose role allows the action (`server/core/permissions.yaml`: `proposal.read`,
`proposal.edit`, `proposal.generate`, `proposal.approve`, `proposal.export`; admin has `*`).

| Method & path | Permission | Purpose |
|---|---|---|
| `GET /` | read | Overview: stage, package stats, support counts, plan, section list (state, version, issue count), inputs, missing inputs, check counts, last export, running job |
| `GET /requirements` | read | Requirements with support, cards and the sections answering them; tender, evaluation, submission |
| `POST /requirements`, `PATCH /requirements/{req}` | edit | Add a requirement; change type/priority/text or mark not applicable |
| `GET /plan`, `PUT /plan` | read / edit | Read; change sections, win themes or brief (Gate 2 only) |
| `GET /inputs`, `PUT /inputs` | read / edit | Bid inputs; saving returns what is still missing |
| `POST /run`, `GET /job` | generate / read | Start the current stage as a background job (409 if one is running); poll it |
| `POST /update` | generate | **Update**: background job that rewrites every written section (approved and edited ones too; old versions stay in history), following an optional `instruction`, then re-runs the checks. From `COMPLETED` it first rolls back to review; before anything is written it generates the proposal instead |
| `DELETE /` | delete | **Delete**: removes `proposal/`, the 02–04 artifacts and the exported files; the bid returns to Gate 1 (`QUALIFICATION`) with its RFP, qualification and evidence kept, so a new proposal can be started. Audited as `DELETE_PROPOSAL`; refused while a job runs |
| `GET /sections/{id}` | read | Section with its issues and history |
| `PUT /sections/{id}` | edit | Save an edit (`base_version` required for conflict detection) |
| `POST /sections/{id}/regenerate` | generate | Rewrite with an instruction |
| `POST /sections/{id}/approve` | approve | Approve (refused with blocking issues) |
| `GET /checks` | read | Full check results |
| `POST /export` | export | Export; 409 with the issue list when blocked; `override_reason` to export anyway |

Gate routes (`/api/gates/{id}/run-stage|advance|rollback`) need a signed-in user with `proposal.generate` /
`proposal.approve` for proposal stages. Gate 1 behaves as before.

Errors map as: conflict / export blocked → 409, unknown id → 404, invalid input / not ready → 400, AI failure → 502.

---

## 13. User interface

The **Proposal** panel appears in Qualification & Review → bid detail once Gate 1 has passed
(`frontend/src/features/bids/ProposalPanel.tsx`, client `frontend/src/api/proposalApi.ts`). It opens on the tab
that fits the stage.

| Tab | Shows / does |
|---|---|
| Requirements | All requirements with quote and page, type, source, support, the sections answering them; mark N/A with a reason; add a missed requirement |
| Plan & inputs | Price grid (totals computed by the server), timeline, team, products, SLAs, answers for gaps, deferral reasons; brief, win themes and outline (editable at Gate 2 only) |
| Sections | Section list with state and issue count; read/edit markdown, regenerate with an instruction, approve; issues and version history |
| Checks & export | Issue list by severity, coverage, export, override with reason, download of the exported files |

**Run** on the bid's command card starts proposal stages as a background job and polls until done. **Approve &
Advance** passes Gates 2 and 3. Stage labels are: 2. Requirements & Plan, 3. Plan & Inputs (Gate 2), 4. Writing &
Checks, 5. Review (Gate 3).

---

## 14. Configuration

- **`engines/proposal/config.yaml`:**
  - models per step; temperature; concurrency (use 1 on the Groq free tier); token limits;
  - extraction thresholds; retrieval sizes;
  - bid-action types; requirement types;
  - outline templates (technical, financial, single);
  - check severities, certification patterns, claim patterns, banned phrases;
  - export formats.

  Every key lists its allowed values.
- **`engines/proposal/branding.yaml`:** template path, company name, colours, font, size, cover page. The Templates
  screen updates values in place, so the comments are kept.
- **`server/core/permissions.yaml`:** who may read, edit, generate, approve or export.

---

## 15. Tests

`tests/test_proposal.py` uses a fake AI that answers like the real one, and the synthetic company pack from Module 1's
tests.

| Test | Proves |
|---|---|
| `test_package_keeps_only_verified_quotes_and_merges_gate1` | Invented quotes are dropped; Gate 1 duplicates are merged; pages are labelled correctly |
| `test_full_flow_from_requirements_to_export` | Stage 2 → Gate 2 not blocked by missing inputs → writing → price total computed by code → compliance matrix → Gate 3 blocked until sections are approved → export: two `.docx` files, no card ids, annexure list |
| `test_checks_block_invented_company_facts_and_prices` | Unknown and internal cards, ISO 9001 not held, invented OEM authorisation, an AI-typed price, an unsupported number and an uncited claim are all caught; approval and export are blocked; export with override is recorded |
| `test_prompts_never_carry_internal_or_restricted_company_data` | No restricted, internal, financial, staff or price data in any AI prompt |
| `test_edits_are_kept_versioned_and_conflicts_refused` | 409 on a stale edit; a re-run keeps human text; regenerate uses the instruction; history is recorded |
| `test_brief_change_marks_written_sections_stale` | A brief change after writing marks sections stale |
| `test_api_requires_permission_and_runs_review_actions` | 401 without sign-in, 403 without permission; edit, approve and blocked export through the API |

The full backend suite (154 tests) and the frontend type-check, build and tests pass.

---

## 16. What was removed

- **Agents:** `agents/business-analyst`, `agents/technical-analyst`, `agents/bid-architect`, `agents/proposal-writer`.
  Stages 2–5 no longer use agents.
- **Old exporter:** `server/formatter/` (the old two-file Business/Technical exporter). Branding moved to
  `engines/proposal/branding.yaml`.
- **Old orchestrator code:** the agent-prompt loader, the parallel analyst/drafter paths, the architect–writer review
  loop and their settings (`parallel_stage2_analysts`, `parallel_stage3_drafts`, `max_architect_writer_loops`).
- **Old agent registrations:** these agents' entries in the model-settings agent list, the Team view, the workspace
  inspector and the run-file rules. One **Proposal Engine** entry replaces them.
- **Old artifacts:** `02a/02b_*_analysis.md`, `03_master_plan.md`, `04_*_draft.md`, `05_human_delta_audit.md`.

---

## 17. Known limits and next steps

- **Data gaps cap quality.** Missing company data (OEM letters, CVs, completion certificates, ISO details) becomes
  recommended text or `[INPUT NEEDED]`. Filling the company pack through the planned admin interface improves
  proposals directly.
- **Forms.** RFP forms (bid form, affidavits) are listed in the package but not filled in; they are submitted by the
  bid team as bid-action items.
- **One editor at a time.** Two people editing one section get a conflict (409), not a merge.
- **Background jobs** are held in memory. A server restart forgets a running job; the stage record in `state.json`
  still shows the outcome.
- **PDF** needs LibreOffice on the server.
