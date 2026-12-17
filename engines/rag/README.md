# Dynamic Company Hybrid RAG Engine (`engines/rag/`)

> **Package Facade:** `from engines.rag import KnowledgeSyncService, KnowledgeRetriever, CompanyContextCompiler, PrivacyGuard`  
> **Scope:** 100% pure-local Hybrid Knowledge Indexing (`LanceDB` + `BM25`), Cross-Encoder Reranking, Fail-Closed PII & Sensitivity Governance, Dynamic Company Profile Compilation, and Empirical Retrieval Benchmarking. (Cloud LLM answer synthesis lives cleanly outside in `server/orchestrator/`.)

---

## 1. Directory Structure

```text
engines/rag/
├── __init__.py                   # Single public package facade & exports
├── README.md                     # Present-state architecture, stack decisions & configuration guide
├── BENCHMARK.md                  # Empirical sync/query latency, Recall@5/MRR/NDCG@5, RAM RSS & Zero-Leakage QA
├── config/
│   ├── settings.yaml             # Embeddings, LanceDB/BM25 retrieval weights, reranker & token budgets
│   ├── governance.yaml           # PII regex placeholders, sensitivity tiers & fail-closed consumer profiles
│   └── schema_adapters.yaml      # Declarative JSON document-tree field mappings (zero hardcoded schemas)
├── core/
│   ├── schemas.py                # Pydantic contracts (`RagCard`, `GovernanceAudit`) & YAML config/path loaders
│   ├── privacy.py                # Fail-closed 3-boundary `PrivacyGuard` driven cleanly by `governance.yaml`
│   ├── indexer.py                # Unified JSON-tree + DataExtractionEngine ingestion, SHA-256 sync & job status
│   ├── retriever.py              # Self-contained Hybrid Pipeline: Dense + BM25 → RRF → ONNX Reranker → ContextBuilder
│   ├── company_context.py        # Dynamic `CompanyContextCompiler` (`company_context.{json,md}` from live corpus)
│   └── benchmark.py              # IR metrics (`recall_at_k`, `mrr`, `ndcg_at_k`) + isolated benchmark & QA runner
└── data/
    ├── authoritative/            # Canonical truth JSONs & signed PDFs
    ├── historical/               # Past bids & supplementary references
    ├── .index/                   # Derived LanceDB + `chunks.json` + unified `manifest.json` + `company_context.*`
    └── benchmarks/               # Raw benchmark telemetry (`latest_benchmark.json`)
```

---

## 2. End-to-End Architecture

```mermaid
flowchart LR
    Src["data/authoritative/\ndata/historical/"] --> Idx["core/indexer.py\n(JSON Tree + DataExtractionEngine\nSHA-256 Incremental Diff)"]
    Idx --> Priv1["core/privacy.py\nBoundary 1: Pre-Index PII &\nRestricted-Tier Sanitization"]
    Priv1 --> Store["data/.index/\nLanceDB Vectors + chunks.json\n+ unified manifest.json"]
    Store --> Ctx["core/company_context.py\nDynamic company_context.{json,md}"]
    Q["Query + consumer_profile\n(Fail-Closed Default: public_proposal)"] --> Ret["core/retriever.py\nDense + BM25 → RRF Fusion →\nONNX Reranker → Token Context"]
    Store --> Ret
    Ret --> Priv2["core/privacy.py\nBoundary 2 & 3: filter_candidates\n+ scrub_output Firewall"]
    Priv2 --> Out["CitedEvidence[] +\nContext + GovernanceAudit"]
```

---

## 3. Design & Stack Decisions

| Layer | Assignment / Job | Chosen Stack & Approach | Alternatives Considered | Why This Choice Wins |
| :--- | :--- | :--- | :--- | :--- |
| **JSON Ingestion** | Index dynamic company registries/profiles without splitting logical items | Schema-driven JSON Document-Tree walker (`config/schema_adapters.yaml`) | Fixed character chunking across raw JSON text | Keeps project records, certifications, and financials intact as atomic `RagCard`s; zero hardcoded field schemas. |
| **Sparse + Dense Retrieval** | Match exact registration IDs/acronyms (`SECP`, `ISO 27001`) alongside semantic queries | **LanceDB (`BAAI/bge-small-en-v1.5` via FastEmbed ONNX)** + **BM25 (`BM25Okapi`)** fused by **RRF** | Dense-only vector search; external vector SaaS (`Pinecone`) | 100% local CPU execution; RRF + Cross-Encoder combines lexical exactness with semantic recall (`BENCHMARK.md`). |
| **Reranking & Authority** | Prioritize authoritative truth over older/superseded drafts | **ONNX Cross-Encoder (`Xenova/ms-marco-MiniLM-L-6-v2`)** + canonical/version/recency multipliers | Unreranked top-k vector similarity | Re-scores `(section_path + text)` pairs cleanly while lifting current canonical records above historical drafts. |
| **Zero-Leakage Security** | Prevent PII or Official Secrets Act / defense client leakage | **Three-Boundary Fail-Closed `PrivacyGuard`** (`config/governance.yaml`) | Post-hoc prompt instructions alone | Redacts CNIC/mobile/IBAN **before** writing `chunks.json`/LanceDB, defaults external callers to `public_proposal`, and scrubs generated output. |
| **Incremental Sync** | Avoid re-embedding unchanged company documents across startups | **SHA-256 Content-Addressed `manifest.json`** (with embedded `index_signature`) | Re-indexing whole folder on every request | Instant no-op detection (`< 0.01s` in `BENCHMARK.md`) and atomic updates when files change. |

---

## 4. Three-Boundary Privacy & Sensitivity Governance (`config/governance.yaml`)

1. **Pre-Index Quarantine (`indexer.py` + `privacy.py`):**
   - PII keys (`cnic`, `passport`, `bank_account`, `personal_phone`, `home_address`) and regex patterns (CNIC, mobile, IBAN) are replaced with `[REDACTED-...]` placeholders **before** writing `chunks.json` or embedding into LanceDB.
   - `restricted_official_secrets_act` & `restricted_defense` records strip identifying fields into anonymized capability cards (`[RESTRICTED-...]`).
2. **Fail-Closed Consumer Profiles (`PrivacyGuard.filter_candidates`):**
   - `public_proposal` *(default)*: Strictly `public_proposal_safe` records only; all confidential/restricted tiers blocked and commercial rates scrubbed.
   - `internal_qualification`: Gate 1–3 analysts, Level 2 Discovery Fit & Bid Chat (`confidential_financial` / `commercial_confidential` allowed; `restricted_*` strictly anonymized).
   - `internal_kb_qa`: Internal KB Assistant (PII masked; `restricted_*` strictly anonymized).
   - Any unknown `consumer_profile` raises `ValueError`.
3. **Output Firewall (`PrivacyGuard.scrub_output`):** Runs final regex, pricing, and forbidden-term scrubbing over assembled context and downstream LLM responses.

---

## 5. Configuration Reference & Benchmarks

- **`config/settings.yaml`:** Controls sync mode (`background_watch` / `manual_batch`), `BAAI/bge-small-en-v1.5`, fusion (`rrf` / `relative_score`), canonical/older multipliers (`1.35` / `0.55`), cross-encoder settings, and token budget (`max_context_tokens: 3500`).
- **Benchmarks:** Empirical sync time, query mode latency (`BM25-only` vs `Dense-only` vs `Hybrid RRF` vs `Hybrid + Cross-Encoder`), Recall@5/MRR/NDCG@5, RAM RSS, and automated Zero-Leakage QA results live in [BENCHMARK.md](BENCHMARK.md) and are reproducible anytime with:

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; from engines.rag import run_rag_benchmarks; run_rag_benchmarks(Path('.'), write_report=True)"
```
