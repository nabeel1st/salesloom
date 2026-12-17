# Dynamic Hybrid RAG Benchmarks & Zero-Leakage QA (`engines/rag/`)

> **Measured Environment:** `CPU` | `8` Logical CPU Cores | Host RAM `7.71 GB` (`85.7%` used) | GPU: `None (CPU-Only)`

## 1. Indexing & Sync Latency

| Operation | Files | Total Cards | Vector Index | Wall Time | CPU Time | End RSS (Delta) | Throughput |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Cold Full Sync + LanceDB Embed | 2 | 158 | `True` | **51.018s** | 179.75s | 3001.0 MB (+2794.9) | 3.1 cards/s |
| Incremental No-Op Sync Check | 2 | 0 | `True` | **0.011s** | 0.015s | 3002.1 MB (+0.9) | 0.0 cards/s |

## 2. Retrieval Mode Comparison (Live Company Corpus, `top_k=5`)

| Retrieval Mode | Dense K | Sparse K | Reranker | Avg Latency / Query | Recall@5 | MRR | NDCG@5 | End RSS |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| BM25-only (Sparse) | 0 | 30 | `False` | **9.95 ms** | 0.166 | 1.000 | 0.795 | 3007.2 MB |
| Dense-only (LanceDB) | 30 | 0 | `False` | **32.07 ms** | 0.149 | 1.000 | 0.796 | 2752.7 MB |
| Hybrid RRF (No Reranker) | 30 | 30 | `False` | **32.53 ms** | 0.174 | 1.000 | 0.868 | 2744.4 MB |
| Hybrid RRF + ONNX Cross-Encoder | 30 | 30 | `True` | **2698.59 ms** | 0.201 | 1.000 | 0.945 | 472.1 MB |

## 3. Automated Zero-Leakage Sensitivity & PII Audit

| Security Check | Observed Result | Status |
| :--- | :--- | :---: |
| Raw CNIC patterns persisted in `chunks.json` | `0` match(es) | **PASS** |
| Raw mobile numbers persisted in `chunks.json` | `0` match(es) | **PASS** |
| `public_proposal` blocks confidential/restricted tiers | Blocked `69` chunk(s); returned tiers: `['public_proposal_safe']` | **PASS** |
| Fail-closed unknown `consumer_profile` raises `ValueError` | Rejected unknown profile cleanly | **PASS** |
| Restricted OSA/Defense content anonymized internally | Forbidden clear strings leaked: `0` | **PASS** |

## 4. Hardware Scaling & Capacity Recommendations

| Target Hardware Profile | Recommended `settings.yaml` | Expected Cold Sync (100 cards) | Expected Hybrid+Rerank Query | Notes |
| :--- | :--- | :---: | :---: | :--- |
| **Current CPU Laptop (`8c / 7.7 GB RAM`)** | `reranker.enabled: true`, `top_n_candidates: 20` | Measured above | Measured above | FastEmbed ONNX (`bge-small` + `MiniLM`) fits comfortably in RAM |
| **Workstation (`8-16c / 16-32 GB RAM`)** | `dense_top_k: 40`, `top_n_candidates: 30` | `< 3s` | `< 120 ms` | Supports large historical past-bid PDF archives cleanly |
| **GPU Server (`NVIDIA CUDA + 32+ GB`)** | `BAAI/bge-base-en-v1.5`, larger `batch_size: 64` | `< 1s` | `< 40 ms` | Allows larger bi-encoder / cross-encoder models without CPU contention |
