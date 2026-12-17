# Dept 4 Qualifier Benchmarks & Zero-Leakage Guardrail QA (`engines/qualifier/`)

> **Measured Environment:** `CPU` | `8` Logical CPU Cores | Host RAM `7.71 GB` (`92.5%` used) | GPU: `None (CPU-Only)`

## 1. Gate 1 Pipeline Stage Latency & Resource Breakdown

> **Source Evaluated:** `v1_RFP-for-RAAST-MOB-INTERNET-BANKING.pdf` (`47` Mandatory | `30` Desirable | `16` RAG Hits across 5 lenses | Pack `10928` est. tokens)

| Stage / Operation | Wall Time | CPU Time | End RSS (Delta) | Output / Payload Metrics |
| :--- | :---: | :---: | :---: | :--- |
| **Context Pack Assembly** (`5-lens RAG + Req Pack`) | **2.194s** | 2.75s | 1406.5 MB (+173.9) | `10928` est. tok (`<= 11000` cap), `5` table(s) |
| **Validator & Invariant Audit** (`100` synthetic reqs) | **4.46 ms** | — | — | Auto-downgraded un-cited GREEN & blocked policy exclusions |
| **Engine Grounding + Render + PII Firewall** (Mocked LLM) | **0.336s** | 0.797s | 1413.2 MB (+6.7) | `35416` B Overview + `37672` B Citations |

## 2. Deterministic Guardrail & Adversarial QA Matrix

| Security / Grounding Check | Observed Behavior | Status |
| :--- | :--- | :---: |
| Prompt token ceiling enforced (`estimated_tokens <= max_pack_tokens`) | `10928 <= 11000` | **PASS** |
| Un-cited `GREEN` auto-downgrade (`GREEN -> YELLOW`) | `YELLOW` (`1` warning(s)) | **PASS** |
| Canonical / policy exclusion blocks `GREEN -> RED` | `RED` | **PASS** |
| Unresolved `MANDATORY YELLOW/RED` forces `GO -> NO-GO` | Verdict forced to `NO-GO` (preserving `GO` on `risk_acknowledged=True`: `True`) | **PASS** |
| Missing team question / citation rejected by `enforce_qualification_invariants` | Raised `ValueError` on missing question | **PASS** |
| Adversarial PII firewall (`CNIC` & `Mobile` scrubbed across all 3 outputs) | Raw CNIC leaks: `0`, Raw mobile leaks: `0` | **PASS** |

## 3. Token Governance & Hardware Scaling Profile

| Runtime Mode | Bottleneck Stage | Expected Wall Time (Per RFP) | Token Budget (`00_decision_requirements` + 5-Lens RAG) |
| :--- | :--- | :---: | :--- |
| **Groq Cloud (`openai/gpt-oss-120b` High Reasoning)** | Cloud LLM JSON synthesis | `3–12s` LLM + `< 1.0s` local pack/render | `<= 11,000` input tokens (`~2,000–4,500` output tokens) |
| **Workstation / Server (Local RAG Reranker `true`)** | Cross-Encoder reranking | `< 1.5s` pack assembly (with `use_reranker: true`) | Identical bounded prompt budget cleanly capped via `settings.yaml` |
