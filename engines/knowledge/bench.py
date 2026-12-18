"""Search benchmark on labeled queries (config `paths.eval_file`, git-ignored: it names real records).

    profile: internal
    queries:
      - q: "disaster recovery data center for a bank"
        relevant: [projects:P-023, capabilities.domains:datacenter_cloud_and_hpc]
      - q: "catering services"          # nothing relevant: the right answer is no results
        relevant: []

Reports recall@k, MRR and hit@1 on answerable queries, how often unanswerable ones correctly return
nothing, and latency, for the configured pipeline and for hybrid search without the reranker.
`grid=True` also sweeps the relevance floors.
"""

from __future__ import annotations

from pathlib import Path
import statistics
import time
from typing import Any, Dict, List, Optional

from engines.knowledge.build import current_knowledge
from engines.knowledge.pack import config, path
from server.shared.io import load_yaml_safe


def _mean(values: List[float]) -> float:
    return round(statistics.mean(values), 4) if values else 0.0


def _metrics(runs: List[Dict[str, Any]], k: int) -> Dict[str, float]:
    recall, reciprocal_rank, hit1 = [], [], []
    for run in (r for r in runs if r["relevant"]):
        ids = run["ids"][:k]
        recall.append(len(set(ids) & run["relevant"]) / min(k, len(run["relevant"])))
        rank = next((i + 1 for i, x in enumerate(ids) if x in run["relevant"]), None)
        reciprocal_rank.append(1 / rank if rank else 0.0)
        hit1.append(1.0 if ids[:1] and ids[0] in run["relevant"] else 0.0)
    empty_correct = [1.0 if not r["ids"] else 0.0 for r in runs if not r["relevant"]]
    result = {"recall": _mean(recall), "mrr": _mean(reciprocal_rank), "hit1": _mean(hit1), "empty_when_nothing_fits": _mean(empty_correct)}
    result["score"] = round((result["recall"] + result["mrr"]) / 2 * 0.7 + result["empty_when_nothing_fits"] * 0.3, 4)
    return result


def _above_floors(hits: List[Dict[str, Any]], dense_floor: float, bm25_floor: float) -> List[str]:
    return [h["id"] for h in hits if h["bm25"] >= bm25_floor or (h["dense"] is not None and h["dense"] >= dense_floor)]


def run_benchmark(eval_file: Optional[str] = None, *, grid: bool = False) -> Dict[str, Any]:
    spec = load_yaml_safe(Path(eval_file) if eval_file else path("eval_file"))
    settings = config()["search"]
    knowledge = current_knowledge()
    profile = spec.get("profile", "internal")
    index = knowledge.index(profile)
    k = int(settings["top_k"])
    known_ids = {d["id"] for d in index.docs}

    knowledge.search("warm up", profile, top_k=1)
    configured, unranked, latencies = [], [], []
    for query in spec["queries"]:
        relevant = set(query.get("relevant") or [])
        start = time.perf_counter()
        result = knowledge.search(query["q"], profile, top_k=k)
        latencies.append((time.perf_counter() - start) * 1000)
        configured.append({"q": query["q"], "relevant": relevant, "ids": [h["id"] for h in result["results"]]})
        everything = index.search(query["q"], top_k=len(index.docs), dense_floor=-1.0, bm25_floor=0.0, rrf_k=settings["rrf_k"])
        unranked.append({"relevant": relevant, "hits": everything["results"]})

    def hybrid(dense_floor: float, bm25_floor: float) -> Dict[str, float]:
        return _metrics([{**r, "ids": _above_floors(r["hits"], dense_floor, bm25_floor)} for r in unranked], k)

    report: Dict[str, Any] = {
        "profile": profile, "queries": len(configured), "answerable": sum(1 for r in configured if r["relevant"]), "k": k,
        "degraded": index.degraded, "unknown_labels": sorted({i for r in configured for i in r["relevant"] if i not in known_ids}),
        "latency_ms": {"p50": round(statistics.median(latencies), 1), "p95": round(sorted(latencies)[int(len(latencies) * 0.95) - 1], 1)},
        "configured": _metrics(configured, k),
        "hybrid_only": hybrid(settings["dense_floor"], settings["bm25_floor"]),
        "misses": [{"q": r["q"], "relevant": sorted(r["relevant"]), "got": r["ids"]} for r in configured
                   if (r["relevant"] and len(set(r["ids"]) & r["relevant"]) < min(k, len(r["relevant"]))) or (not r["relevant"] and r["ids"])],
    }
    if grid:
        rows = [{"dense_floor": d / 100, "bm25_floor": b / 100, **hybrid(d / 100, b / 100)} for d in range(50, 81, 2) for b in range(20, 61, 5)]
        report["floor_grid_best"] = sorted(rows, key=lambda r: -r["score"])[:5]
    return report


# ------------------------------------------------------------------ yes/no fact checks

def _combined(verdicts: List[Dict[str, Any]]) -> str:
    """How Gate 1 reads a requirement's verdicts: any NOT_MET -> NOT_MET, all MET -> MET, else UNKNOWN."""
    outcomes = {v["verdict"] for v in verdicts}
    if not verdicts:
        return "NONE"
    if "NOT_MET" in outcomes:
        return "NOT_MET"
    return "MET" if outcomes == {"MET"} else "UNKNOWN"


def _default_llm(system: str, user: str) -> tuple[str, Dict[str, Any]]:
    from engines.knowledge.pack import REPO_ROOT
    from server.llm.groq_client import DEFAULT_VISION_MODEL, GroqClient, resolve_groq_model

    client = GroqClient(REPO_ROOT, model=resolve_groq_model(REPO_ROOT, "gate1_qualifier", DEFAULT_VISION_MODEL))
    if not client.is_configured():
        raise RuntimeError("GROQ_API_KEY is not configured")
    done = client.complete([{"role": "system", "content": system}, {"role": "user", "content": user}],
                           temperature=0.0, max_tokens=8000, json_mode=True)
    return done.content, {"model": done.model, "tokens": done.total_tokens, "latency_ms": done.latency_ms}


def run_fact_benchmark(eval_file: Optional[str] = None, *, llm=None) -> Dict[str, Any]:
    """Requirement text -> the LLM writes criteria (with Gate 1's rules and catalog) -> local verdicts,
    compared with labeled answers (config `paths.fact_eval_file`, git-ignored). The key safety number is
    `false_met`: requirements answered MET that are not met."""
    import json

    from engines.qualifier.core.context_pack import PROFILE, format_fact_catalog
    from engines.qualifier.core.engine import CRITERIA_RULES

    spec = load_yaml_safe(Path(eval_file) if eval_file else path("fact_eval_file"))
    knowledge = current_knowledge()
    cases = spec["cases"]
    system = (
        "You write machine-checkable eligibility criteria for tender requirements.\n" + CRITERIA_RULES
        + "\nReturn ONLY JSON: {\"criteria\": {\"<case number>\": [criterion, ...]}}. Use [] when the catalog cannot "
        "answer a requirement (forms, declarations, anything not in the catalog).\n\n"
        f"### Company Profile\n{knowledge.summary(PROFILE)}\n\n### Company Fact Catalog\n{format_fact_catalog(knowledge.catalog(PROFILE))}"
    )
    user = f"Bid submission date: {spec.get('bid_date', '')}\n\n" + "\n".join(f"{i}. {c['requirement']}" for i, c in enumerate(cases, 1))
    start = time.perf_counter()
    raw, usage = (llm or _default_llm)(system, user)
    try:
        written = json.loads(raw).get("criteria") or {}
    except (json.JSONDecodeError, AttributeError):
        written = {}

    rows = []
    for number, case in enumerate(cases, 1):
        criteria = [c for c in (written.get(str(number)) or []) if isinstance(c, dict)]
        verdicts = [v for v in knowledge.evaluate(criteria, PROFILE) if v is not None]
        got = _combined(verdicts)
        expected = case["expected"]
        used = {c.get("fact") or c.get("facts") for c in criteria}
        rows.append({
            "case": number, "requirement": case["requirement"], "expected": expected, "got": got,
            "exact": got == expected, "safe": got == expected or got in (case.get("acceptable") or []),
            "false_met": got == "MET" and expected != "MET",
            "fact_hit": (not case.get("facts")) or bool(used & set(case["facts"])),
            "criteria": criteria, "reasons": [f"{v['verdict']}: {v['reason']}" for v in verdicts],
        })
    count = len(rows) or 1
    return {
        "cases": len(rows), **usage, "elapsed_ms": round((time.perf_counter() - start) * 1000),
        "exact_accuracy": round(sum(r["exact"] for r in rows) / count, 3),
        "safe_accuracy": round(sum(r["safe"] for r in rows) / count, 3),
        "false_met": [r["case"] for r in rows if r["false_met"]],
        "right_fact_used": round(sum(r["fact_hit"] for r in rows) / count, 3),
        "by_expected": {e: f"{sum(r['exact'] for r in rows if r['expected'] == e)}/{sum(1 for r in rows if r['expected'] == e)}"
                        for e in sorted({r["expected"] for r in rows})},
        "misses": [r for r in rows if not r["safe"] or not r["fact_hit"]],
    }
