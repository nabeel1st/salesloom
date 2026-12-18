# Pipeline Orchestrator (`server/orchestrator/`)

**Owns:** running each bid stage (`run_stage`) and the workspace chat (`chat_service.py`).
Stage 1 uses the `rfp-qualifier` agent. Stages 2–5 call the proposal engine (`engines/proposal/`); there are no other agents.

---

## 1. Execution modes (`config.yaml`)

`OrchestratorRunner` (`runner.py`) picks a driver for **Gate 1 qualification** from `orchestrator.llm_mode` (or `LLM_MODE`):
- **`groq-direct`** (default): Groq Cloud through `GroqClient`.
- **`openclaw`**: the registered OpenClaw `rfp-qualifier` agent, given exact workspace file paths.

Proposal stages always call Groq through `engines/proposal` (models in `engines/proposal/config.yaml`).
`runner.proposal_ai_call` can be replaced in tests with a fake AI.

---

## 2. Stage handlers (`STAGE_HANDLERS` in `stage_handlers.py`)

| Stage | Runs | Writes | Gate |
| :--- | :--- | :--- | :--- |
| **`QUALIFICATION`** | `rfp-qualifier` | `01_overview_and_gaps.md`, `01_qualification.json` | **Gate 1** (locks the RFP text) |
| **`ANALYSIS`** | `proposal.prepare` | `proposal/rfp_package.json`, `rfp_index/`, `matrix.json`, `plan.json`; `02_compliance_matrix.md`, `03_proposal_plan.md` | auto-advances |
| **`MASTER_PLAN`** | `proposal.make_plan` (re-plan) | `proposal/plan.json`, `03_proposal_plan.md` | **Gate 2**: passed automatically after `ANALYSIS` when `engines/proposal/config.yaml → auto_write: true` (the same run then writes the proposal); a human gate only when it is false or someone rolls back to change the plan |
| **`DRAFTING`** | `proposal.draft` | `proposal/sections/*.json`, `checks.json`, `04_checks.md` | auto-advances |
| **`FINAL_REVIEW`** | `proposal.run_checks` | `proposal/checks.json`, `04_checks.md` | **Gate 3** (all sections approved, no blocking issue) |

Export (`BidPipeline.export_deliverables` → `proposal.export_proposal`) writes `output/*.docx` and `output/manifest.json`.

---

## 3. Files

- `config.yaml`: Gate 1 `llm_mode`, `model`, `tier_profile`, token limits and the qualifier's OpenClaw id.
- `runner.py`: `OrchestratorRunner`, which runs a stage, records token usage and auto-advances.
- `stage_handlers.py`: one function per stage, registered in `STAGE_HANDLERS`.
- `chat_service.py`: the bid workspace chat.
