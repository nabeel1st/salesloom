"""Retrieval Quality Metrics & Reproducible RAG Benchmark Runner (`engines/rag/core/benchmark.py`).

Consolidates information-retrieval metrics (`recall_at_k`, `precision_at_k`, `mrr`,
`ndcg_at_k`, `citation_validity`) alongside an isolated empirical benchmark suite
that measures sync latency, query modes, RAM RSS, and Zero-Leakage Governance QA
and publishes `engines/rag/BENCHMARK.md` + `engines/rag/data/benchmarks/latest_benchmark.json`.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
import shutil
import tempfile
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence

from engines.rag.core.company_context import CompanyContextCompiler
from engines.rag.core.indexer import KnowledgeSyncService
from engines.rag.core.privacy import PrivacyGuard
from engines.rag.core.retriever import KnowledgeRetriever
from server.shared.telemetry import sample_resource_snapshot


# ==============================================================================
# 1. Pure Information Retrieval & Citation Metrics
# ==============================================================================

def recall_at_k(retrieved: Sequence[str], relevant: Mapping[str, float], k: int) -> float:
    rel = {i for i, g in relevant.items() if g > 0}
    if not rel:
        return 0.0
    return len(rel & set(retrieved[:k])) / len(rel)


def precision_at_k(retrieved: Sequence[str], relevant: Mapping[str, float], k: int) -> float:
    if k <= 0:
        return 0.0
    rel = {i for i, g in relevant.items() if g > 0}
    return sum(1 for i in retrieved[:k] if i in rel) / k


def mrr(retrieved: Sequence[str], relevant: Mapping[str, float], k: Optional[int] = None) -> float:
    for rank, item in enumerate(retrieved[:k] if k else retrieved, start=1):
        if relevant.get(item, 0) > 0:
            return 1.0 / rank
    return 0.0


def _dcg(gains: Sequence[float]) -> float:
    return sum((2**g - 1) / math.log2(i + 2) for i, g in enumerate(gains))


def ndcg_at_k(retrieved: Sequence[str], relevant: Mapping[str, float], k: int) -> float:
    gains = [relevant.get(i, 0.0) for i in retrieved[:k]]
    ideal = sorted((g for g in relevant.values() if g > 0), reverse=True)[:k]
    idcg = _dcg(ideal)
    return _dcg(gains) / idcg if idcg > 0 else 0.0


def citation_validity(cited: Sequence[str], context_sources: Sequence[str]) -> float:
    """Fraction of cited [source: ...] references present in retrieved context (1.0 = zero fabrication)."""
    if not cited:
        return 1.0
    ctx = set(context_sources)
    return sum(1 for c in cited if c in ctx) / len(cited)


# ==============================================================================
# 2. Isolated Empirical Benchmark & Governance QA Suite
# ==============================================================================

_EVAL_QUERIES: List[Dict[str, Any]] = [
    {
        "name": "Corporate Legal & Registrations",
        "query": "SECP NTN PSEB legal incorporation registered headquarters",
        "match_any": ("secp", "pseb", "incorporat", "corporate identity", "registered"),
    },
    {
        "name": "Quality & Security Certifications",
        "query": "ISO 9001 ISO 27001 CMMI level 2 quality certification",
        "match_any": ("iso", "cmmi", "certification"),
    },
    {
        "name": "Audited Financials & Turnover",
        "query": "audited financial statements annual turnover PKR FY2024 assets",
        "match_any": ("turnover", "audited", "financial", "revenue", "tax"),
    },
    {
        "name": "Fintech & Payment Systems",
        "query": "RAAST digital banking mobile payments fintech core switch",
        "match_any": ("raast", "banking", "payment", "fintech", "1link", "digital"),
    },
    {
        "name": "Cloud, DevOps & Engineering Stack",
        "query": "AWS Azure Kubernetes microservices Docker cloud DevOps architecture",
        "match_any": ("cloud", "kubernetes", "docker", "microservices", "aws", "devops"),
    },
]

_CNIC_RAW_RE = re.compile(r"\b\d{5}-\d{7}-\d\b")
_PK_MOBILE_RAW_RE = re.compile(r"(?<!\d)(?:\+92[-\s]?|0)3\d{2}[-\s]?\d{7}\b")


def _render_benchmark_markdown(report: Dict[str, Any]) -> str:
    hw = report["hardware"]
    sync = report["sync_runs"]
    lines: List[str] = [
        "# Dynamic Hybrid RAG Benchmarks & Zero-Leakage QA (`engines/rag/`)",
        "",
        f"> **Measured Environment:** `{hw['device'].upper()}` | `{hw['cpu_cores']}` Logical CPU Cores | Host RAM `{hw['host_ram_total_gb']} GB` (`{hw['host_ram_used_pct']}%` used) | GPU: `{hw['gpu_name'] or 'None (CPU-Only)'}`",
        "",
        "## 1. Indexing & Sync Latency",
        "",
        "| Operation | Files | Total Cards | Vector Index | Wall Time | CPU Time | End RSS (Delta) | Throughput |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for s in sync:
        lines.append(
            f"| {s['label']} | {s['indexed_files']} | {s['total_chunks']} | `{s['vector_index_active']}` | "
            f"**{s['wall_s']}s** | {s['cpu_time_s']}s | {s['rss_end_mb']} MB ({s['rss_delta_mb']:+.1f}) | {s['chunks_per_sec']} cards/s |"
        )

    lines.extend([
        "",
        "## 2. Retrieval Mode Comparison (Live Company Corpus, `top_k=5`)",
        "",
        "| Retrieval Mode | Dense K | Sparse K | Reranker | Avg Latency / Query | Recall@5 | MRR | NDCG@5 | End RSS |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ])
    for m in report["query_modes"]:
        lines.append(
            f"| {m['mode']} | {m['dense_top_k']} | {m['sparse_top_k']} | `{m['use_reranker']}` | "
            f"**{m['avg_latency_ms']} ms** | {m['mean_recall_at_5']:.3f} | {m['mean_mrr']:.3f} | "
            f"{m['mean_ndcg_at_5']:.3f} | {m['rss_end_mb']} MB |"
        )

    gov = report["governance_audit"]
    lines.extend([
        "",
        "## 3. Automated Zero-Leakage Sensitivity & PII Audit",
        "",
        "| Security Check | Observed Result | Status |",
        "| :--- | :--- | :---: |",
        f"| Raw CNIC patterns persisted in `chunks.json` | `{gov['raw_cnic_in_chunks']}` match(es) | **{'PASS' if gov['raw_cnic_in_chunks'] == 0 else 'FAIL'}** |",
        f"| Raw mobile numbers persisted in `chunks.json` | `{gov['raw_mobile_in_chunks']}` match(es) | **{'PASS' if gov['raw_mobile_in_chunks'] == 0 else 'FAIL'}** |",
        f"| `public_proposal` blocks confidential/restricted tiers | Blocked `{gov['public_blocked_count']}` chunk(s); returned tiers: `{gov['public_returned_tiers'] or ['none']}` | **{'PASS' if gov['public_only_safe'] else 'FAIL'}** |",
        f"| Fail-closed unknown `consumer_profile` raises `ValueError` | Rejected unknown profile cleanly | **{'PASS' if gov['unknown_profile_rejected'] else 'FAIL'}** |",
        f"| Restricted OSA/Defense content anonymized internally | Forbidden clear strings leaked: `{gov['restricted_leaks']}` | **{'PASS' if gov['restricted_leaks'] == 0 else 'FAIL'}** |",
        "",
        "## 4. Hardware Scaling & Capacity Recommendations",
        "",
        "| Target Hardware Profile | Recommended `settings.yaml` | Expected Cold Sync (100 cards) | Expected Hybrid+Rerank Query | Notes |",
        "| :--- | :--- | :---: | :---: | :--- |",
        "| **Current CPU Laptop (`8c / 7.7 GB RAM`)** | `reranker.enabled: true`, `top_n_candidates: 20` | Measured above | Measured above | FastEmbed ONNX (`bge-small` + `MiniLM`) fits comfortably in RAM |",
        "| **Workstation (`8-16c / 16-32 GB RAM`)** | `dense_top_k: 40`, `top_n_candidates: 30` | `< 3s` | `< 120 ms` | Supports large historical past-bid PDF archives cleanly |",
        "| **GPU Server (`NVIDIA CUDA + 32+ GB`)** | `BAAI/bge-base-en-v1.5`, larger `batch_size: 64` | `< 1s` | `< 40 ms` | Allows larger bi-encoder / cross-encoder models without CPU contention |",
    ])
    return "\n".join(lines).strip() + "\n"


def run_rag_benchmarks(root_dir: Path, *, write_report: bool = True) -> Dict[str, Any]:
    """Runs isolated sync, retrieval accuracy/latency, and governance QA against live RAG data."""
    repo = Path(root_dir).resolve()
    with tempfile.TemporaryDirectory(prefix="rag_bench_") as tmp_str:
        tmp_repo = Path(tmp_str)
        shutil.copy2(repo / "config.yaml", tmp_repo / "config.yaml")
        shutil.copytree(repo / "engines" / "rag" / "config", tmp_repo / "engines" / "rag" / "config")
        auth_src = repo / "engines" / "rag" / "data" / "authoritative"
        hist_src = repo / "engines" / "rag" / "data" / "historical"
        if auth_src.is_dir():
            shutil.copytree(auth_src, tmp_repo / "engines" / "rag" / "data" / "authoritative")
        else:
            (tmp_repo / "engines" / "rag" / "data" / "authoritative").mkdir(parents=True, exist_ok=True)
        if hist_src.is_dir():
            shutil.copytree(hist_src, tmp_repo / "engines" / "rag" / "data" / "historical")
        else:
            (tmp_repo / "engines" / "rag" / "data" / "historical").mkdir(parents=True, exist_ok=True)

        sync_svc = KnowledgeSyncService(root_dir=tmp_repo)
        sync_runs: List[Dict[str, Any]] = []

        for label, force in (("Cold Full Sync + LanceDB Embed", True), ("Incremental No-Op Sync Check", False)):
            before = sample_resource_snapshot()
            t0 = time.perf_counter()
            stats = sync_svc.sync_once(force=force)
            elapsed_s = max(round(time.perf_counter() - t0, 3), 0.001)
            after = sample_resource_snapshot()
            total_cards = int(stats.get("total_chunks") or stats.get("chunks") or 0)
            sync_runs.append({
                "label": label,
                "indexed_files": int(stats.get("indexed_files", 0)),
                "total_chunks": total_cards,
                "vector_index_active": bool(stats.get("vector_index_active", True)),
                "wall_s": elapsed_s,
                "cpu_time_s": round(max(0.0, after["process_cpu_time_s"] - before["process_cpu_time_s"]), 3),
                "rss_end_mb": after["process_rss_mb"],
                "rss_delta_mb": round(after["process_rss_mb"] - before["process_rss_mb"], 1),
                "chunks_per_sec": round(total_cards / elapsed_s, 1) if total_cards else 0.0,
            })

        CompanyContextCompiler(root_dir=tmp_repo).compile(force=True, use_llm=False)
        chunks = json.loads(sync_svc.chunks_file.read_text(encoding="utf-8")) if sync_svc.chunks_file.is_file() else []

        # Build dynamic relevant chunk map per evaluation query from indexed corpus
        eval_cases: List[Dict[str, Any]] = []
        for qdef in _EVAL_QUERIES:
            rel_map = {
                rec["chunk_id"]: 1.0
                for rec in chunks
                if any(
                    kw in f"{rec.get('section_path', '')} {rec.get('text', '')}".lower()
                    for kw in qdef["match_any"]
                )
            }
            if rel_map:
                eval_cases.append({"name": qdef["name"], "query": qdef["query"], "relevant": rel_map})

        mode_specs = [
            {"mode": "BM25-only (Sparse)", "dense_top_k": 0, "sparse_top_k": 30, "use_reranker": False},
            {"mode": "Dense-only (LanceDB)", "dense_top_k": 30, "sparse_top_k": 0, "use_reranker": False},
            {"mode": "Hybrid RRF (No Reranker)", "dense_top_k": 30, "sparse_top_k": 30, "use_reranker": False},
            {"mode": "Hybrid RRF + ONNX Cross-Encoder", "dense_top_k": 30, "sparse_top_k": 30, "use_reranker": True},
        ]

        query_modes: List[Dict[str, Any]] = []
        for spec in mode_specs:
            ret = KnowledgeRetriever(root_dir=tmp_repo)
            ret.kb_cfg.setdefault("retrieval", {})["dense_top_k"] = spec["dense_top_k"]
            ret.kb_cfg.setdefault("retrieval", {})["sparse_top_k"] = spec["sparse_top_k"]

            # Warm index bundle once so query timing reflects steady-state retrieval latency
            if eval_cases:
                ret._retrieve_ranked(
                    eval_cases[0]["query"],
                    top_k=5,
                    use_reranker=spec["use_reranker"],
                    consumer_profile="internal_qualification",
                )

            latencies_ms: List[float] = []
            recalls: List[float] = []
            mrrs: List[float] = []
            ndcgs: List[float] = []
            for ec in eval_cases:
                qt0 = time.perf_counter()
                ranked = ret._retrieve_ranked(
                    ec["query"],
                    top_k=5,
                    use_reranker=spec["use_reranker"],
                    consumer_profile="internal_qualification",
                )
                latencies_ms.append((time.perf_counter() - qt0) * 1000.0)
                retrieved_ids = [c.chunk_id for c in ranked[:5]]
                recalls.append(recall_at_k(retrieved_ids, ec["relevant"], 5))
                mrrs.append(mrr(retrieved_ids, ec["relevant"], 5))
                ndcgs.append(ndcg_at_k(retrieved_ids, ec["relevant"], 5))

            snap = sample_resource_snapshot()
            n_q = max(len(eval_cases), 1)
            query_modes.append({
                "mode": spec["mode"],
                "dense_top_k": spec["dense_top_k"],
                "sparse_top_k": spec["sparse_top_k"],
                "use_reranker": spec["use_reranker"],
                "queries_evaluated": len(eval_cases),
                "avg_latency_ms": round(sum(latencies_ms) / n_q, 2),
                "mean_recall_at_5": round(sum(recalls) / n_q, 4),
                "mean_mrr": round(sum(mrrs) / n_q, 4),
                "mean_ndcg_at_5": round(sum(ndcgs) / n_q, 4),
                "rss_end_mb": snap["process_rss_mb"],
            })

        # Zero-Leakage Sensitivity & PII Audit
        raw_cnic_hits = sum(1 for c in chunks if _CNIC_RAW_RE.search(str(c.get("text") or "")))
        raw_mobile_hits = sum(1 for c in chunks if _PK_MOBILE_RAW_RE.search(str(c.get("text") or "")))

        ret_gov = KnowledgeRetriever(root_dir=tmp_repo)
        pub_bundle = ret_gov.retrieve_context(
            "company financials turnover Official Secrets Act defense contract",
            top_k=6,
            consumer_profile="public_proposal",
            use_reranker=False,
        )
        pub_tiers = sorted({ev.sensitivity_tier for ev in pub_bundle["evidence"]})
        pub_only_safe = all(t == "public_proposal_safe" for t in pub_tiers)

        int_bundle = ret_gov.retrieve_context(
            "Official Secrets Act restricted defense engagement",
            top_k=6,
            consumer_profile="internal_qualification",
            use_reranker=False,
        )
        restricted_leaks = 0
        for ev in int_bundle["evidence"]:
            if ev.sensitivity_tier in {"restricted_defense", "restricted_official_secrets_act"}:
                if "[RESTRICTED-" not in ev.snippet:
                    restricted_leaks += 1

        unknown_rejected = False
        try:
            PrivacyGuard(tmp_repo).filter_candidates(chunks, consumer_profile="untrusted_external")
        except ValueError:
            unknown_rejected = True

        report: Dict[str, Any] = {
            "hardware": sample_resource_snapshot(),
            "corpus_chunks": len(chunks),
            "sync_runs": sync_runs,
            "query_modes": query_modes,
            "governance_audit": {
                "raw_cnic_in_chunks": raw_cnic_hits,
                "raw_mobile_in_chunks": raw_mobile_hits,
                "public_blocked_count": pub_bundle["governance"]["blocked_by_sensitivity"],
                "public_returned_tiers": pub_tiers,
                "public_only_safe": pub_only_safe,
                "unknown_profile_rejected": unknown_rejected,
                "restricted_leaks": restricted_leaks,
            },
        }

        if write_report:
            bench_dir = repo / "engines" / "rag" / "data" / "benchmarks"
            bench_dir.mkdir(parents=True, exist_ok=True)
            (bench_dir / "latest_benchmark.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            (repo / "engines" / "rag" / "BENCHMARK.md").write_text(
                _render_benchmark_markdown(report),
                encoding="utf-8",
            )
        return report
