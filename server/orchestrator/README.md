# Multi-Agent Pipeline Orchestrator (`server/orchestrator/`)

**Owner Stages:** Stage 1–5 Pipeline Orchestration (`rfp-qualifier`, `rfp-business-analyst`, `rfp-technical-analyst`, `rfp-bid-architect`, `rfp-proposal-writer`) + Workspace Chat (`chat_service.py`).

---

## 1. Execution Modes (`config.yaml`)

`OrchestratorRunner` (`runner.py`) supports two runtime drivers selected via `orchestrator.llm_mode` or environment `LLM_MODE`:
- **`groq-direct`** (default): Runs directly against Groq Cloud (`openai/gpt-oss-120b` via `GroqClient`) using agent system prompts loaded from `agents/<role>/` (`AGENTS.md`, `SKILL.md`, `SOUL.md`, `USER.md`) with `<untrusted_rfp_document>` prompt-injection fencing.
- **`openclaw`**: Invokes registered OpenClaw CLI agents (`invoke_openclaw_agent_cli`) supplying exact absolute workspace file paths.

---

## 2. Stage Handler Registry (`STAGE_HANDLERS` in `stage_handlers.py`)

| Stage (`PipelineStage`) | Agent(s) Invoked | Artifacts Written | Gate / Loop Policy |
| :--- | :--- | :--- | :--- |
| **`QUALIFICATION`** | `rfp-qualifier` | `01_go_no_go_decision.md`, `01_requirements_citations.md`, `01_management_overview.md`, `01_overview_and_gaps.md`, `01_qualification.json` | Audited by `QualificationValidator`; pauses at **Gate 1**. |
| **`ANALYSIS`** | `rfp-business-analyst` + `rfp-technical-analyst` | `02a_business_analysis.md`, `02b_technical_analysis.md` | Parallel execution (`parallel_stage2_analysts: true`); auto-advances on clean completion. |
| **`MASTER_PLAN`** | `rfp-bid-architect` (Mode A) | `03_master_plan.md` | Synthesizes Stage 2 analyses; pauses at **Gate 2**. |
| **`DRAFTING`** | `rfp-proposal-writer` + `rfp-bid-architect` (Mode B) | `04_business_draft.md`, `04_technical_draft.md` | Bounded revision loop (`max_architect_writer_loops: 2`); auto-advances to `FINAL_REVIEW`. |
| **`FINAL_REVIEW`** | `rfp-bid-architect` (Mode C) | `05_human_delta_audit.md` | Read-only post-human-edit compliance check before final export/sign-off (**Gate 3**). |

---

## 3. Files

- `config.yaml` — Default `llm_mode`, `model`, `tier_profile`, `max_output_tokens` (`8192`), `max_chunk_tokens` (`48000`), concurrency toggles, and OpenClaw agent IDs.
- `runner.py` — `OrchestratorRunner` lifecycle, token usage tracking, chunked summarization, and agent prompt loader.
- `stage_handlers.py` — Isolated per-stage execution functions registered in `STAGE_HANDLERS`.
- `chat_service.py` — Conversational Bid Workspace chat + proposed artifact fix helper.
