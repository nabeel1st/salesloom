# Module 1 Redesign: Intake & Extraction (D2) and Qualification (D3)

Status: **Approved for implementation** · Written 2026-12-21 · Replaces the legacy parse → distill → single-call qualifier flow.

> **Review copy:** the plan is reviewed and commented on in the shared doc "Module 1 redesign: Intake & Extraction (D2) and Qualification (D3)": https://claude.ai/artifact/LWfMnpuWK7j2dm5uoT6Cbr. Changes agreed there are copied back into this file.

This file is the single reference for the redesign: why it is needed, what exists today, the target design, the contracts between departments, the load and isolation model, the AI call budget, the legacy code to remove and the build order. Do not use the old code or its flow as the template; it is described here only so it can be removed safely.

---

## 0. Progress since the plan (as of 2026-12-21)

Parts of Phases 1, 4, 5 and 6 shipped early as interim steps; the queue, the D2 capture package and the D3 split are still to build. Everything below takes effect after the backend restart.

| Area | What shipped | Where | Plan phase |
|---|---|---|---|
| Qualify progress | The qualify job names its bid (`rfp_id`) from the start. Progress (steps, percent, elapsed, Stop) shows on the bid's Qualification & Review page; Tender Discovery shows only the sweep. "Read the RFP" fires when reading starts. | `engines/discovery/core/handoff.py`, `server/api/routes/discovery.py`, `frontend/src/features/bids/QualifyProgress.tsx` | 1 (interim: still one thread per job, no queue) |
| Exact sources | Every requirement, clause and key fact gets a code-checked RFP quote (verified, closest match or none) and a code-resolved reference, behind a Citation button. | `engines/qualifier/core/sources.py`, applied when the report is read | 4 and 6 (interim until D2 writes `01_extraction.json`) |
| D3 output | Requirements carry `rfp_quote` and `description`. New `clauses[]` (5–15 contract terms). Snapshot adds `pre_bid_meeting`, `joint_venture`, `bid_security_form`, `bid_security_in_favor_of`, `bid_security_submission`. Gaps carry `kind`: blocker, action, risk or decision. | `engines/qualifier/core/engine.py` | 5 |
| Gate 1 page | "Gaps & actions" by kind, a Clauses tab, descriptions per requirement, new key-fact rows with citations. | `WorkflowView.tsx`, `ClausesPanel.tsx`, `SourceCite.tsx` | 6 |

**Findings that change the plan**

- **Output cap:** `qwen/qwen3.6-27b` on Groq accepts at most 16,384 output tokens per call (20,000 was rejected). The single Gate 1 call now returns requirements, gaps, snapshot and clauses in one answer, so long tenders will hit that cap. This confirms the D3 split (status batches plus a small synthesis) and D2's windowed extraction.
- **Quotes must be checked by code:** none of the stored requirements on 4 existing bids carried a verbatim quote. Code matching found the RFP line for most of them (13 of 16, 18 of 23); the rest show the reference only.
- **"Blockers" were mostly not blockers:** on AJK, 3 were actions, 2 risks and 1 a decision; none would get the bid rejected. Gap `kind` is now part of the D3 contract, and only `blocker` stops a bid.
- **Bid-security details** (amount, form, payee, submission) sit on several lines near "bid security / earnest money". Code extraction found them on 4 of 5 bids, so D2 extraction should capture them as items of type `amount` and `form`, with verified quotes.

## 0b. Expert review: recommendations

The design holds; the main risks now are in rollout, not architecture. Most important first:

1. **Golden set before new code.** Freeze 5 real tenders with hand-checked expectations (Voice AI digital, WAF mixed, KPPRA scanned, epads multi-file, AJK one page): page count, key facts, 10 sampled requirements with exact quotes. Every phase is accepted against it; regressions show in CI.
2. **Ship behind a switch, run in shadow first.** `intake.engine: legacy | v2`; for 1–2 weeks new tenders run through both, and the comparison report decides the cutover.
3. **Thin vertical slice first:** digital PDF, D2 → D3 → Gate 1 page, on Voice AI, before scanned pages and Office files.
4. **Vision where it adds information.** A digital page with no images or tables is fully captured by its text layer; read with vision only pages with images, tables or unreadable text ("read everything" stays an option). Expected saving on digital tenders: about 40–60% of vision calls, to be measured.
5. **Typed extraction** (requirement, criterion, clause, date, amount, form, deliverable, key facts), each with a verified quote; retires the interim `sources.py` matching.
6. **Record and replay AI calls in tests;** one nightly live run catches model drift. Two current tests call Groq live on every run.
7. **Expose the running code version** (`/health` with git commit and start time; UI banner when the server is older than the code).
8. **Process manager in production** (Windows service, restart on failure, one-command deploy); `API_RELOAD=1` for development only.
9. **A person only where code cannot decide:** blocked pages and closest-match quotes on mandatory requirements go to a short review queue (about 5–10 minutes per scanned tender).
10. **Quality per bid, not only cost:** pages verified/blocked, word coverage, share of quotes verified, calls, tokens, cost. These numbers decide the cutover.

---

## 1. Goal

Turn the tender material that Discovery delivers (attachments + portal metadata) into:

1. **The source of truth for the RFP**: every word of every attachment, unchanged. Not rephrased, not summarised, not reordered, nothing missing. Only the layout is normalised (one section per document, page markers, tables as Markdown).
2. **A verified requirement list**: every requirement, criterion, date and amount, each with its exact quote and page, checked by code against the source.
3. **The qualification result**: Go/No-Go, a traffic-light matrix against company data, and an overview with gaps.

Everything downstream (Gate 1, Module 2 analysis and proposals) reads only these locked outputs. Nothing after intake ever parses the original files again.

### Decisions already taken

| Topic | Decision |
|---|---|
| Normalisation | Layout only. Words, numbers and order never change. |
| A page that can't be read or verified | Retry, then **block**. Gate 1 can't be approved while any page is blocked. |
| Gate 1 remarks | Kept in a separate file (`00_gate1_remarks.md`), never appended into the source of truth. |
| Work split | Two departments: **D2 Intake & Extraction** and **D3 Qualification**. |
| D2 → D3 hand-off | Automatic when D2 is clean. Controlled by config (`intake.auto_qualify`). |
| Running many bids | A **persistent job queue** with a fixed number of workers and a shared rate limit on Groq calls. |
| OpenClaw driver for Gate 1 | **Removed.** Direct Groq calls only. |
| Module 2 requirements | Module 2 **reuses** D2's verified list. The big model also runs a **missed-requirement check** while it works and adds anything D2 missed, verified the same way. |
| Data loss | Not acceptable. No single reader (code or AI) is trusted alone; every page is read twice and cross-checked. |

---

## 2. Current state (diagnosis)

### 2.1 What happens today

| Step | Where | What it does | AI calls | Measured |
|---|---|---|---|---|
| Parse | `BidPipeline.create_workspace` → `_parse_and_write_artifacts` (`server/core/pipeline.py`) → `DocReader.read_to_workspace_cache` (`engines/qualifier/core/doc_reader.py`) | Reads each page as text or with Qwen vision, 3 pages per call, capped per PDF | 1 per 3 flagged pages | WAF 78 pp: 75 vision pages, 191k tokens · KPPRA 79 pp: 73 vision pages, 216k tokens · fad_cad09 16 pp: 48k · Voice AI 36 pp: 2 vision pages, 4.9k |
| Prepare | `QualificationEngine.run` → `pack_assembler.assemble` (`engines/qualifier/core/context_pack.py`) | Long documents (>32k chars) are condensed by extra Qwen calls (at most 18 windows, output capped at 42k chars), then the tender text is cut to `max_pack_tokens*4` and company data is added | 0–18 | varies |
| Decide | `_invoke_structured_llm` → `_call_llm_turn` (`engines/qualifier/core/engine.py`) | **One** call extracts every requirement, checks each against the company and writes the summary, as a JSON answer of up to 14k tokens | 1 + retries | AJK 23.5k tokens / 31.5 s · KPPRA 33.5k / 24.1 s · WAF 31.9k / 25.6 s · Voice AI 60.5k / 52.8 s |
| Check and write | `_build_and_validate_report`, render, scrub | Guardrails, privacy scrub, writes `01_overview_and_gaps.md` + `01_qualification.json` (twice) | 0 | <1 s |
| Lock | `finalize_ground_truth` at Gate 1 approval | Copies `raw_parsed_rfp.md` to `artifacts/00_parsed_rfp.md` and appends the remarks | 0 | — |

### 2.2 Defects found (with evidence)

**Source-of-truth quality**
1. **Reasoning text leaks into the source.** `<think>` blocks were found in `00_parsed_rfp.md` for AJK and KPPRA.
2. **Pages silently empty.** KPPRA has 4 empty pages with no warning.
3. **Text lost on hard pages.** WAF p76 has 20% word coverage against the PDF's own text: the vision model looped on underscores and lost Form T2. Also p75 88%, p67 92%, p32 95%, p38 96%.
4. **Nothing checks completeness.** No page is compared against the PDF's stored text, and scanned pages get no second reading.
5. **Batching 3 pages per call** causes splitting errors (`_split_vlm_batch_by_page`) and truncation at 4096 tokens.
6. **The cap `max_vlm_pages_per_pdf`** silently skips vision for pages past the limit.
7. **Digital table extraction** drops text inside the table area and appends tables at the end of the page, which changes the reading order.
8. **Different paths for single and multiple files** in `read_to_workspace_cache`, giving different layouts.
9. **Remarks are appended into the source of truth** at lock time, mixing human text with tender text.
10. **The shared cache** (`engines/qualifier/data/.cache/<doc_id>`) is keyed by document id plus a config signature. It doesn't include file content or prompt version, so it can serve stale pages.

**Qualification**

11. **Condensing and truncation** (`context_pack`) mean the decision call never sees the whole tender for large bids, so requirements on unseen pages are silently lost.
12. **One call does three jobs** (extract, check, summarise). The large JSON answer causes `json_validate_failed`, dropped requirements, and a full re-run on any failure.
13. **Requirement quotes aren't checked** against the source, so an invented or reworded requirement can pass.
14. **A company-data change** (`recheck_facts`) re-checks facts, but any real re-qualification re-runs everything, including the tender work.

**Orchestration and load**

15. **Parsing runs inside `create_workspace`**, before the workspace state exists: no stage record, no progress, no resume. Cancel or failure deletes the workspace.
16. **One daemon thread per bid** (`server/core/registry.py`, `_ACTIVE_INTAKE_THREADS`). No global queue, no shared rate limit, and in-flight work is lost on restart.
17. **The OpenClaw driver** calls the agent with no session id (`engine.py` `_call_llm_turn` → `invoke_openclaw_agent_json`), so every bid would share the agent's default conversation. Off today (`llm.mode: groq-direct`), but it's a context-mixing hazard.
18. **Module 2 extracts requirements again** with gpt-oss from markdown it re-parses itself (`engines/proposal/package.py` `split_pages`). That gives two extractions, two sets of IDs, and drift between Gate 1 and the proposal.
19. **Test-only branches in production code**, a dead `_md_cell`, and the double write of the overview.

---

## 3. Target design

### 3.1 Departments

```
D1 Discovery ─► D2 Intake & Extraction ─► D3 Qualification ─► Gate 1 (human) ─► D4 Proposal (Module 2)
 portal crawl    capture + verify +         company check +      approve/lock      gpt-oss analysis
 exact names     requirement list           Go/No-Go + overview                    + missed-requirement check
 (exists)        (Qwen, new)                (Qwen, new)                            (exists, adapted)
```

| Dept | Input | Output | AI | Runs again when |
|---|---|---|---|---|
| **D1 Discovery** | Portal listing | `tender_record.json` (metadata + portal notice text), original files under their exact names, SHA-256 per file | none | New listing or corrigendum |
| **D2 Intake & Extraction** | D1's files + `tender_record.json` | `00_parsed_rfp.md`, `00_pages.json`, `00_capture_report.json`, `01_extraction.json`, `capture/` | Qwen (vision + text) | A tender file is added or changed |
| **D3 Qualification** | D2 outputs (read-only) + company knowledge | `01_qualification.json`, `01_overview_and_gaps.md` | Qwen | Company data changes, or a Gate 1 remark is added |
| **Gate 1** | D2 + D3 outputs, blocked-page review | `00_gate1_remarks.md`, `00_lock.json` | none | — |
| **D4 Proposal** | Locked D2/D3 outputs + remarks + knowledge | Analysis, plan, proposals | gpt-oss | — |

Each department is a separate **job** in the queue, with its own stage record, progress, retries and cost ledger. D3 never reads the original files; D4 never re-parses anything.

### 3.2 End-to-end flow

```
Discovery hand-off
  └─ create workspace (instant: copy files, hashes, state = INTAKE_QUEUED)       ← no parsing here any more
      └─ enqueue job D2(rfp_id)

D2 job
  1. Inventory     list every file (unpack archives), hash, type, page count, encryption check
  2. Normalise     Word/PowerPoint/RTF/ODT → PDF (LibreOffice); Excel/CSV → cell grid; images → 1-page items
  3. Capture       per page: stored text (code) + Qwen vision (1 page per call, temperature 0, reasoning off)
  4. Verify        per page: cross-check (rules in 3.3) → VERIFIED / VERIFIED_TEXT_LAYER / NEEDS_REVIEW / BLOCKED
  5. Retry         failed pages: up to N retries (different crop or split), then BLOCKED
  6. Assemble      00_parsed_rfp.md + 00_pages.json + 00_capture_report.json
  7. Extract       windows of ~8k tokens on page boundaries → Qwen per window, in parallel → items with exact quote + page
  8. Verify quotes code finds every quote in the source; rejects anything not found; one re-ask per rejected item
  9. Merge         deduplicate, assign IDs (REQ-001…), attach citations (clause, heading, page) → 01_extraction.json
 10. Hand-off      if no BLOCKED page and intake.auto_qualify → enqueue D3; else state = NEEDS_REVIEW

D3 job
  1. Load          01_extraction.json + company knowledge (external view)
  2. Check         requirements in batches of ~25 → Qwen → status per requirement (GREEN/YELLOW/RED) with company evidence ids
  3. Facts         code evaluates eligibility criteria against company facts (existing engines/knowledge evaluate)
  4. Synthesise    one small Qwen call: overview, gaps, risks, Go/No-Go (reads the results, not the tender)
  5. Guardrails    existing validator rules + privacy scrub
  6. Write         01_qualification.json + 01_overview_and_gaps.md (once) → state READY_FOR_GATE_1

Gate 1 (human)
  - review NEEDS_REVIEW/BLOCKED pages (fix by hand or accept the stored text), add remarks
  - approve → 00_lock.json records the hash of every locked file; remarks → 00_gate1_remarks.md

D4 (Module 2): see section 7
```

### 3.3 D2 capture rules

| Input | Reader 1 (code) | Reader 2 (Qwen vision) | Accepted when |
|---|---|---|---|
| Digital PDF page | Every stored word in reading order + image regions | 1 page per call | ≥ `coverage_min` (99.5%) of stored words appear in order in the vision text; **every number matches exactly**; vision-only words allowed only where the page has images |
| Scanned page / image | none | Two independent readings | Readings agree ≥ `agreement_min` (98%) of words and 100% of numbers. Disagreements go to a third reading; unresolved spans are marked `[UNCERTAIN: a / b]` and the page becomes NEEDS_REVIEW |
| Mixed page | Stored words | Vision; second reading for the image areas | Stored words fully covered; image areas follow the scanned rule |
| Word/PowerPoint/RTF/ODT | Converted to PDF by LibreOffice (keeps numbering, headers, footers, text boxes), then the digital rule | as digital | as digital |
| Excel/CSV | Every cell as displayed, all sheets, merged cells noted | none | Cell count in = cell count out |
| ZIP/RAR | Unpacked recursively (size, count and depth limits) | none | Every inner file listed in the inventory |
| Encrypted/corrupt/unknown | none | none | BLOCKED with the reason |

**Choosing the page text:** use the vision text if verified (better layout and tables); otherwise the stored text if it is complete and the page has no images; otherwise retry, then BLOCKED.

**Vision call rules:**
- One page per call, temperature 0, reasoning disabled, and `<think>…</think>` stripped defensively.
- `finish_reason=length` means retry with the page split into overlapping halves.
- A repetition detector (a token run repeated more than N times) means retry with a stricter prompt.
- Dense A3 pages (bills of quantities) are split into halves up front.
- The cache key is `sha256(file) + page + render_dpi + prompt_version + model`.

**Page status:** `VERIFIED` · `VERIFIED_TEXT_LAYER` · `NEEDS_REVIEW` · `BLOCKED`.

**Layout of `00_parsed_rfp.md`:** a `## Document N: <exact file name>` section per file, starting with the portal notice; corrigenda after the originals in issue order; `### [Page N]` on every page; tables as Markdown; running headers and footers kept.

### 3.4 D2 extraction rules (no lost or invented requirements)

- **Windows:** split the page records at page boundaries into windows of ~8k tokens, with one page of overlap. No cap, no condensing; every page is in at least one window.
- **Per window,** Qwen returns items `{type: requirement|criterion|date|amount|form|deliverable, text, quote, page, mandatory, clause}`. The `quote` must be copied exactly.
- **Code** normalises whitespace and finds the quote in the window's pages. If it isn't found, the item is sent back once with the reason; if it still isn't found, it is dropped and logged in `01_extraction.json.rejected`.
- **Coverage sweep:** code lists every sentence containing obligation words (`shall`, `must`, `required`, `mandatory`, `should`, `will be`, `not less than`, `at least`, `minimum`, `bidder`, plus Urdu equivalents later) and marks the ones no accepted quote covers. Those go to one Qwen re-ask per window ("are these requirements?"). Anything still uncovered is recorded as `unreviewed_obligations` for D4's missed-requirement check (section 7).
- **Merge:** deduplicate overlapping items by normalised quote; IDs are stable (`REQ-###` in page order); citations come from `engines/proposal/citations.py` (clause, heading, page).
- **Output `01_extraction.json`:** `{version, source_hash, windows:[{id, pages}], items:[…], rejected:[…], unreviewed_obligations:[…], coverage:{pages_total, pages_in_windows}}`.

### 3.5 D3 qualification rules

- Reads **only** `01_extraction.json` and company knowledge. It never sees the tender text, so it can't extract or reword requirements.
- **Status checks** run in batches of ~25 requirements, each call with the same company context. Output per requirement: `{id, status, reason, evidence_ids}`. Code checks that every input id has exactly one answer; missing ones are re-asked once, then marked YELLOW "not assessed".
- **Eligibility facts** (turnover, years, headcount, certifications) are evaluated by code from company facts, as today. The AI never sees the values.
- **Synthesis:** one call over the results (no tender text) writes the overview, gaps, risks, bidder questions and Go/No-Go. The answer is small, so no oversized JSON.
- **A company-data change** re-runs only D3, in seconds, with no tender work.
- **The Gate 1 page also needs**:
  - clauses (contract and commercial terms, each with verified quote, reference and plain-English description);
  - key facts: pre-bid meeting, joint venture / consortium, and bid security (earnest money) amount, form, payee and submission guidelines;
  - gap kinds (blocker = the bid would be rejected; action; risk; decision);
  - a one- or two-sentence description per requirement.

  In the split design, quotes, clauses and key facts come from D2's verified extraction items; D3 adds only descriptions, statuses and gap kinds.

---

## 4. Contracts (files per workspace)

| File | Written by | Read by | Locked at Gate 1 |
|---|---|---|---|
| `input/<exact names>` | D1 hand-off | D2 | yes (hash) |
| `tender_record.json` | D1 | D2, D3 (metadata) | yes |
| `capture/<doc>/p###.json` | D2 | D2 retries, review screen | no (evidence) |
| `artifacts/00_parsed_rfp.md` | D2 | humans, D4 | **yes** |
| `artifacts/00_pages.json` | D2 | D2 extraction, citations, D4 | **yes** |
| `artifacts/00_capture_report.json` | D2 | Gate 1 UI, ops | yes |
| `artifacts/01_extraction.json` | D2 | D3, D4 | **yes** |
| `artifacts/01_qualification.json` | D3 | Gate 1 UI, D4 | yes |
| `artifacts/01_overview_and_gaps.md` | D3 | Gate 1 UI | yes |
| `artifacts/00_gate1_remarks.md` | Gate 1 | D4 | yes |
| `artifacts/00_lock.json` | Gate 1 | everyone (integrity check) | — |
| `ledger/llm_calls.jsonl` | every AI call | ops, cost screen | no |

**`00_pages.json`:** `{version, documents:[{index, file_name, sha256, kind, pages:[{n, status, method, text, headings:[…], tables:int, coverage, agreement, retries}]}]}`. This is the single structure every later step uses (search, citations, Module 2).

All schemas get a `version` field and Pydantic models in `server/core/schemas.py`. Writers use `atomic_write_text` (with `replace_with_retry`).

---

## 5. Load, queue and isolation

### 5.1 Persistent job queue

- **Table `jobs`** in the existing SQLAlchemy database (`server/core/database.py`): `id, rfp_id, kind (D2|D3|D4_*), status (queued|running|done|failed|blocked|cancelled), attempts, priority, created_at, started_at, heartbeat_at, finished_at, error, payload_json`.
- **Worker pool:** `queue.workers` threads (default 3) in the server process. Each claims one job atomically (`UPDATE … WHERE status='queued'` ordered by priority and age), heart-beats every 15 s, and writes progress to the bid's state.
- **Restart safety:** on start-up, `running` jobs whose heartbeat is older than 2 minutes go back to `queued`. Per-page capture files mean a resumed D2 skips finished pages.
- **Fairness:** a bid's D2 page calls go through the shared limiter, so one 300-page tender can't starve the others; `queue.max_pages_in_flight_per_bid` caps it.
- **Cancel:** sets `cancelled`; the worker checks between pages and stops. The workspace is **kept** (no more `rmtree`), so it can be resumed.
- **Later:** the queue interface (`enqueue`, `claim`, `heartbeat`, `complete`, `fail`) is small, so it can move to Redis/RQ or Celery when we run on several machines, without touching the departments.

### 5.2 Shared rate limiter (Groq)

- **A token bucket per model**, shared by all workers: `requests_per_minute`, `tokens_per_minute`, `max_concurrent`. Values come from `config.yaml` (fill in from the Groq account's limits).
- **429 responses** respect `retry-after`, with jittered backoff; they count against the call's own retry budget, not the job's.
- Every call goes through one function, `server/llm/gateway.py: call(model, messages, *, bid, dept, purpose, …)`, which applies the limiter, logs to the ledger and tags the bid.

### 5.3 Isolation: no mixing between bids

- **Stateless calls:** every AI call is a fresh request built only from that bid's files. There is no conversation history and no shared agent session (OpenClaw removed).
- **Bid context object:** `BidContext(rfp_id, workspace, file_hashes, job_id)`, created per job and passed explicitly. Prompt builders refuse a path outside `ctx.workspace`.
- **No module-level mutable state** for bid data; engine objects are created per job. Shared caches are keyed by content hash only (so reuse is safe and intended).
- **Every ledger line** carries `rfp_id`, `job_id`, `dept`, `purpose`, the model, the hash of the prompt inputs, tokens, latency, retries and outcome.
- **Output guard:** before writing, code checks that the result's `source_hash` equals the bid's current source hash.
- **Test:** two bids run together on fake AI responses; assert that no file, ledger line or quote of bid A appears in bid B.

---

## 6. AI calls, time and cost

Measured: ~2,800 tokens per vision page; the current Gate 1 call uses 23k–60k tokens at 25–53 s. Estimated: 5–8 s per vision call, 6 calls in parallel per worker. **Cost = tokens × the Groq rate for each model.** The rates are not in the repo; add them to `config.yaml` (`llm.pricing`) and the ledger reports actual cost per bid and per department.

### 6.1 Calls per bid

| Department | Calls | Tokens each | Parallel |
|---|---|---|---|
| D2 capture, digital page | 1 vision | ~2.8k | yes |
| D2 capture, scanned page | 2 vision (+1 on disagreement, ~10% of pages) | ~2.8k | yes |
| D2 retries | ~5% of pages | ~2.8k | yes |
| D2 extraction | 1 per ~8k-token window (+ re-asks) | ~10–12k | yes |
| D3 status checks | 1 per 25 requirements | ~6–8k | yes |
| D3 synthesis | 1 | ~6–10k | — |

### 6.2 Per-bid estimate

| Bid | Pages | D2 vision calls | D2 tokens | D3 tokens | Total | Today | Wall time (new, 1 worker) |
|---|---|---|---|---|---|---|---|
| Voice AI (digital) | 36 | ~38 | ~105k + ~45k extraction | ~25k | **~175k** | ~65k | ~1.5–2 min |
| WAF (mostly scanned) | 79 | ~170 | ~475k + ~60k | ~30k | **~565k** | ~225k | ~3.5–4.5 min |
| KPPRA (scanned) | 80 | ~175 | ~490k + ~60k | ~30k | **~580k** | ~250k | ~3.5–4.5 min |
| AJK (1 page) | 1 | 2–3 | ~8k + ~10k | ~10k | **~28k** | ~27k | ~30 s |

Scanned bids cost about 2–2.5× more tokens than today; that is what full verification costs. Digital bids are close to today. Savings:
- Module 2 no longer re-extracts requirements with gpt-oss.
- Re-qualification after a company-data change costs only D3 (~25–30k tokens).
- Files reused across bids, or unchanged originals beside a new corrigendum, are never re-read (content-hash cache).

### 6.3 Daily load (20 bids)

Assuming a mix of ~60% scanned, ~80 pages on average:
- ~1,600 pages, ~3,000 vision calls, ~10–11M tokens per day.
- With 3 workers and the limiter, a batch of 20 finishes in roughly 30–45 minutes. The real ceiling is the Groq account's tokens-per-minute limit, not our code.
- The cost screen (section 8) shows the day's spend against `llm.daily_budget`. Above `intake.confirm_pages_over` pages (default 150), D2 waits for a person to confirm before capture starts.

---

## 7. D4 (Module 2) changes

1. **Reuse:** `engines/proposal/package.py` builds the package from `00_pages.json` and `01_extraction.json`, not by re-parsing markdown. Requirement IDs and citations stay the same from Gate 1 to the proposal.
2. **Missed-requirement check (runtime, big model):**
   - Input: `unreviewed_obligations` from D2, plus every page that has **no** accepted requirement but does contain obligation words, plus the requirement list.
   - gpt-oss is asked, per window of these candidates: "Which of these are bid requirements that the list does not cover?"
   - Each proposed addition must carry an exact quote; code checks it against `00_pages.json`. Verified ones are added as `REQ-A##` with `source: "analysis"` and shown in the Requirements view with an "Added at analysis" tag, so a human sees them. Unverifiable ones are logged and dropped.
   - Cost scales with candidates, not with the whole tender. Config `proposal.missed_check: off | candidates (default) | full`; `full` sends every window and costs about the size of the tender in gpt-oss input tokens.
3. Remarks come from `00_gate1_remarks.md`; the locked files are checked against `00_lock.json` before Module 2 starts.

---

## 8. Configuration (new keys in `config.yaml`)

```yaml
intake:
  auto_qualify: true            # D2 → D3 automatically when no page is BLOCKED
  coverage_min: 0.995           # digital page: share of stored words found in vision text
  agreement_min: 0.98           # scanned page: agreement between two readings
  numbers_must_match: true
  max_retries_per_page: 2
  render_dpi: 200
  confirm_pages_over: 150       # human confirmation before capture of very large tenders
  window_tokens: 8000
  archive_limits: {max_files: 500, max_total_mb: 1024, max_depth: 3}
qualification:
  status_batch_size: 25
queue:
  workers: 3
  max_pages_in_flight_per_bid: 6
  stale_heartbeat_seconds: 120
llm:
  limits:                       # fill in from the Groq account
    qwen/qwen3.6-27b:   {rpm: 0, tpm: 0, max_concurrent: 6}
    openai/gpt-oss-120b: {rpm: 0, tpm: 0, max_concurrent: 4}
  pricing:                      # USD per 1M tokens, fill in from the Groq account
    qwen/qwen3.6-27b:   {input: 0, output: 0}
    openai/gpt-oss-120b: {input: 0, output: 0}
  daily_budget_usd: 0           # 0 = no limit
proposal:
  missed_check: candidates      # off | candidates | full
```

The UI additions:
- per-bid progress (pages captured/verified/blocked);
- a blocked-page review screen (page image beside both readings, with accept/edit);
- a cost line per bid and per department;
- the day's total.

---

## 9. Code layout

```
engines/intake/                 NEW (D2)
  inventory.py    files, archives, hashes, types, page counts
  convert.py      LibreOffice → PDF; Excel/CSV → cell grid
  textlayer.py    stored words in reading order, image regions (PyMuPDF)
  vision.py       one-page Qwen reading, think-strip, loop/length detection, page split
  verify.py       coverage, agreement, number match, status
  assemble.py     00_parsed_rfp.md, 00_pages.json, 00_capture_report.json
  extract.py      windows, per-window extraction, quote verification, obligation sweep, merge → 01_extraction.json
  cache.py        content-hash cache (file sha + page + dpi + prompt version + model)
  prompts/        vision.md, extract.md (versioned)
engines/qualifier/              SLIMMED (D3)
  engine.py       load extraction → status batches → facts → synthesis → guardrails → write
  validator.py    kept (guardrails)
  renderer.py     kept (overview markdown)
server/jobs/                    NEW
  queue.py        jobs table, enqueue/claim/heartbeat/complete/fail, stale recovery
  workers.py      worker pool, dispatch by job kind, cancel
server/llm/gateway.py           NEW: one entry point, limiter, ledger, bid tag
```

---

## 10. Legacy code to remove

| Remove | Replaced by |
|---|---|
| `engines/qualifier/core/doc_reader.py` (page triage, 3-page batches, per-PDF cap, format readers, `read_to_workspace_cache`, `finalize_ground_truth`) | `engines/intake/*`, Gate 1 lock |
| `engines/qualifier/core/context_pack.py` distiller and truncation | D2 windows + D3 reading only the extraction |
| `engines/qualifier/core/archive_unpacker.py` | `engines/intake/inventory.py` (with limits) |
| `engines/qualifier/data/.cache` | `engines/intake/cache.py` (content hash) |
| Parsing inside `BidPipeline.create_workspace` / `append_input_files` | Enqueue D2 |
| `_ACTIVE_INTAKE_THREADS` thread-per-bid in `server/core/registry.py` | `server/jobs/` |
| OpenClaw path for Gate 1 (`driver`, `openclaw_invoker`, `invoke_openclaw_agent_json` use in the qualifier, `_should_use_openclaw`, `agents.qualifier`) | Groq gateway only |
| The single 14k-token Gate 1 call, `_recover_requirements_array` | D2 extraction + D3 batches + synthesis |
| `package.split_pages` and Module 2's own requirement extraction | `00_pages.json` + `01_extraction.json` + missed-requirement check |
| Test-only branches in production code, dead `_md_cell`, double overview write | removed |

**Migration:** existing workspaces keep working read-only. A command `python -m engines.intake.migrate <rfp_id>` re-captures a bid and writes a comparison report (pages recovered, words recovered, requirements added or removed). Run it on AJK, KPPRA, WAF and Voice AI and review the reports before switching over.

---

## 11. Build order

Re-sequenced after the expert review (section 0b): digital PDFs go end to end before scanned pages and Office files.

| Phase | Scope | Done when | Estimate |
|---|---|---|---|
| 0 | Golden set: 5 tenders with hand-checked expectations; recorded AI responses; quality report script | The report runs on today's pipeline and records its baseline | 1–2 days |
| 1 | AI gateway (limiter, ledger, bid tag), persistent queue and workers, `/health` code version with stale-server banner | Two bids run together and survive a restart; ledger correct; banner shows on a stale server | 2–3 days |
| 2 | D2 slice: digital PDF capture (text layer; vision on pages with tables or images), `00_pages.json`, capture report, `intake.engine` switch | Voice AI: every page verified, word coverage ≥ 99.5%, running in shadow beside the legacy reader | 2–3 days |
| 3 | Typed extraction: windows, quote check, obligation sweep, key facts and clauses → `01_extraction.json` | Golden set: ≥ 95% of items with verified quotes; every key fact found where the RFP states it | 2–3 days |
| 4 | D3 split: status batches, facts, synthesis, gap kinds; the Gate 1 page reads the extraction | Gate 1 equal or better on the golden set; re-qualify in < 30 s; no call needs more than 8k output tokens | 2 days |
| 5 | Scanned pages: two vision readings, agreement check, retry, BLOCKED; review queue for blocked pages and closest-match quotes | KPPRA and WAF: every page verified or blocked, none silent; WAF p76 recovered or blocked | 3 days |
| 6 | Gate 1 lock (`00_lock.json`), separate remarks, Module 2 reuse and missed-requirement check | Same requirement ids and quotes from Gate 1 to the proposal | 2 days |
| 7 | Word and PowerPoint (LibreOffice), Excel and CSV, images, archives | Golden fixtures pass for each type | 1–2 days |
| 8 | Shadow period, cutover, legacy removal, quality and cost screen | Shadow parity signed off; legacy files removed | 1–2 days + shadow |

Total about **3 weeks of build plus 1–2 weeks of shadow running**. Each phase ships working on its own and ends with a commit message.

---

## 12. Tests

- **Golden fixtures** (`tests/fixtures/intake/`): a digital PDF, a scanned PDF, a mixed page, a page of underscores (the WAF p76 case), a dense A3 bill of quantities, a Word file with numbering, an Excel file with merged cells, a nested ZIP, an encrypted PDF.
- **Verification unit tests:** coverage, agreement, number mismatch, loop detection, `<think>` stripping.
- **Extraction:** an invented quote is rejected; an obligation sentence not covered appears in `unreviewed_obligations`.
- **D3:** every requirement gets exactly one status; the AI never receives company values.
- **Queue:** claim race, stale recovery, cancel keeps the workspace, per-bid fairness.
- **Isolation:** two bids run together; nothing crosses over.
- **End to end with fake AI:** Discovery hand-off → D2 → D3 → Gate 1 → Module 2 package uses the same IDs.

---

## 13. Risks

| Risk | Mitigation |
|---|---|
| The AI invents or rewords text | Digital pages: stored words must be covered, extras only on images. Scanned pages: two readings must agree, numbers 100%. Extraction quotes are verified against the source. |
| The AI misses text | Coverage check, agreement check plus a third reading, retry, then BLOCKED. Never silent. |
| A requirement is missed by extraction | Obligation sweep in D2, plus the missed-requirement check in D4 with verified quotes |
| Groq rate limits at 20 bids/day | Shared limiter, persistent queue, per-bid fairness, resumable per page |
| A model is retired or changed | Model in config; prompt version and model in the cache key; the comparison report on switch |
| Urdu or broken embedded fonts | Unreadable stored text is detected (character-class check), so the page is treated as scanned |
| Very large tenders | No silent cap; confirmation above `confirm_pages_over` |
| Confidential tenders (NDA) | Every page image goes to Groq. **Open:** policy decision needed (allowed, self-hosted vision, or manual route). |
| LibreOffice not on the server | **Open:** install needed for Office conversion; until then Word files use python-docx text, verified against Word's own text, and are marked `VERIFIED_TEXT_LAYER` |

## 14. Still open

1. Groq rate limits and prices for `qwen/qwen3.6-27b` and `openai/gpt-oss-120b` (for `llm.limits` and `llm.pricing`). Known: `qwen/qwen3.6-27b` returns at most 16,384 output tokens per call; every call in this plan stays well under it.
2. The NDA policy for sending page images to Groq.
3. Permission to install LibreOffice on the server.
4. Thresholds: confirm `coverage_min` 99.5%, `agreement_min` 98%, numbers 100%.
5. `confirm_pages_over` (default 150) and `daily_budget_usd`.

Decisions that set the order and size of the build (the recommended default is used until decided):

6. **Vision on digital pages:** only pages with tables, images or unreadable text, or every page? Recommended: only those, with "every page" as an option per bid.
7. **Tender mix:** share scanned / digital / Word-Excel / Urdu. Decides whether Phase 5 (scanned) or Phase 7 (Office) comes first. Default: scanned first.
8. **Volume:** is 20 bids a day a peak or an average, and how many must run at once? Sets the worker count and database queue vs Redis. Default: database queue, 3 workers.
9. **Reviewers:** who reviews blocked pages and closest-match quotes, and how fast? Default: the bid analyst who owns the bid, same working day.
10. **Shadow period:** 1 or 2 weeks, and who signs off the cutover? Recommended: 2 weeks, signed off against the quality report.
11. **Re-qualification after a company-data change:** automatic (nightly, open bids only) or on request? Recommended: automatic nightly.
12. **Hosting in the next 6 months:** one server or several machines? Default: one server, queue kept swappable.
13. **Page images:** keep rendered images for the review screen (about 25 MB per bid) or render on demand? Recommended: on demand, cached 7 days.
