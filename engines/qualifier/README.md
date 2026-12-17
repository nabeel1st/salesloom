# Stage 1 Qualification & Go / No-Go Engine (`engines/qualifier/`)

> **Package Facade:** `from engines.qualifier import QualificationEngine, QualificationPackAssembler, QualificationValidator`  
> **Scope:** Gate 1 Opportunity Qualification combining verbatim solicitation reading ([doc_reader.py](file:///c:/Users/ai.project/rfp-bid-engine/engines/qualifier/core/doc_reader.py)), 5-lens Company Hybrid RAG evidence (`engines/rag/`), `qwen/qwen3.6-27b` synthesis, deterministic citation/red-flag guardrails, fail-closed PII output scrubbing, and one consolidated executive human deliverable.

---

## 1. Directory Structure

```text
engines/qualifier/
├── __init__.py                   # Public facade exporting Engine, PackAssembler, Validator, Renderer & Benchmark
├── README.md                     # Present-state Gate 1 architecture, guardrails & configuration reference
├── BENCHMARK.md                  # Empirical Pack/Validator/Renderer latency, token budget & adversarial QA results
├── config/
│   └── settings.yaml             # Traffic-light rules, red-flag patterns, override governance & 5-lens RAG budget
├── core/
│   ├── context_pack.py           # Bounded Dept 1 + Dept 2 + 5-lens Dept 3 `QualificationPackAssembler`
│   ├── engine.py                 # Structured Groq synthesis, citation grounding, PrivacyGuard & state telemetry
│   ├── validator.py              # `QualificationValidator`, canonical exclusion checks & `hook_validate_qualification`
│   ├── renderer.py               # Consolidated human deliverable (`01_overview_and_gaps.md`)
│   └── benchmark.py              # Isolated real-PDF + adversarial QA benchmark runner (`latest_benchmark.json`)
└── data/
    └── benchmarks/               # Raw benchmark telemetry (`latest_benchmark.json`)
```

---

## 2. End-to-End Gate 1 Pipeline

```mermaid
flowchart LR
    In["Workspace Inputs\n00_parsed_structure.json + state.json"] --> Pack["core/context_pack.py\n5-Lens Hybrid RAG\n(consumer_profile='internal_qualification')\n<= max_pack_tokens"]
    Pack --> Eng["core/engine.py\nStructured Groq Synthesis\n(openai/gpt-oss-120b JSON Mode\n+ 1-Retry Repair)"]
    Eng --> Ground["Deterministic Grounding\nVerify every [source: ...] file\nexists in RAG catalog"]
    Ground --> Val["core/validator.py\nAuto-Downgrade un-cited GREEN -> YELLOW\nCanonical Exclusions -> RED\nMandatory Gap -> NO-GO"]
    Val --> Inv["enforce_qualification_invariants()\nUnique IDs, Citations, Open Questions"]
    Inv --> Priv["engines/rag PrivacyGuard\nscrub_output() PII & OSA Firewall"]
    Priv --> Out1["01_overview_and_gaps.md\n(Executive Summary, Snapshot, Eval Strategy,\nTraffic-Light Req & Gaps, Best Experience, Advice)"]
    Priv --> Out2["01_qualification.json\n(Gate 1 UI & Override State)"]
```

---

## 3. Core Design & Guardrail Decisions

| Layer | Assignment / Job | Chosen Design | Alternatives Considered | Why This Design Wins |
| :--- | :--- | :--- | :--- | :--- |
| **Scoring Model** | Classify opportunity fit cleanly for Gate 1 review | **Traffic-Light Matrix Only** (`GREEN` / `YELLOW` / `RED`) separating `MANDATORY` vs `DESIRABLE` | Arbitrary numeric `0–100` match scores | Numeric averages hide single fatal mandatory disqualifiers; traffic lights make gaps and human actions unambiguous. |
| **Anti-Hallucination** | Prevent fabricated company proofs in `GREEN` items | **Cross-Check + Auto-Downgrade** (`QualificationValidator`) | Trusting raw LLM JSON output directly | Every `GREEN` item must cite an actual local file from `company_data` / `engines/rag`; unverified claims automatically downgrade to `YELLOW`. |
| **Override Governance** | Allow leadership override without hiding compliance risk | **Adversarial Override (`risk_acknowledged: true`)** | Hard lock blocking Gate 1 permanently; silent override | Teams can override `NO-GO -> GO` when commercially justified, while `RISK_ACKNOWLEDGED` remains stamped internally (and stripped from client `.docx` exports). |
| **Deliverables** | Present high-signal Gate 1 review without file sprawl | **1 Unified Markdown Deliverable + 1 Machine JSON** (`01_overview_and_gaps.md`, `01_qualification.json`) | Splitting overview, citations, and decision brief across 3–5 separate files | Executives and Bid Engineers review Executive Summary, Snapshot, Strategy, `[Page N] <-> [source: ...]` Requirements & Gaps, Best Experiences, and Bid Advice inside one document (`01_overview_and_gaps.md`). |
| **PII & Confidentiality** | Stop CNICs, personal mobiles, or classified details in Gate 1 docs | **`PrivacyGuard.scrub_output(..., consumer_profile='internal_qualification')`** | Prompt-only negative instructions | Deterministic regex & tier firewall guarantees `0` leaked CNIC/mobile strings across all 3 saved artifacts (`BENCHMARK.md`). |

---

## 4. Configuration Reference (`config/settings.yaml`) & Benchmarks

- **`qualification` & `override_governance`:** Defines traffic-light semantics, obligation keywords, `allow_force_override`, `require_risk_acknowledged_flag`, and `require_citations_for_green`.
- **`red_flag_rules`:** Holds custom policy exclusion patterns (`label`, `patterns`, `severity: RED`), automatically merged at runtime with dynamic exclusions extracted from `company_context.json`.
- **`context_pack`:** Bounds Stage 1 prompts (`max_pack_tokens: 11000`, `max_mandatory_reqs: 60`, `max_desirable_reqs: 30`, `max_tables: 8`, `top_k_per_lens: 4`, `use_reranker: false`) across 5 RAG query lenses (`statutory_legal`, `financial_capacity`, `capabilities_and_certs`, `past_performance`, `exclusions_and_readiness`).
- **Benchmarks:** Empirical latency, RAM RSS, validator timing, and adversarial PII QA results live in [BENCHMARK.md](BENCHMARK.md) and are reproducible anytime with:

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; from engines.qualifier import run_qualifier_benchmarks; run_qualifier_benchmarks(Path('.'), write_report=True)"
```
