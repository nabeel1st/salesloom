"""Qualify benchmark: tenders from the discovery archive to a GO / NO-GO, timed and costed stage by stage.

    python -m benchmarks.qualify_bench --tender waf --tender voice_ai --tender <archive folder> [--cold]

A tender is a golden-set name (tests/golden/<name>.json) or a discovery archive folder (the one holding
tender_record.json). Stages, as the qualify job runs them:
  collect      the tender's files from the discovery archive, archives unpacked (portal download time is not
               included: the files are already in the archive when a tender is qualified from its card)
  read         every page read: code scan + Qwen page checks. --cold clears the reading cache first (a first read)
  preliminary  the preliminary verdict (runs during the read): measured from the start of reading to its result
  gate1        extraction, checks, statuses and overview, then the verdict
Measured per stage: wall time; CPU time and peak memory of the whole process tree (page-scan processes included);
lowest free RAM; AI calls, input/output tokens, rate-limiter waits, retries, cost. Writes
benchmarks/results/qualify_<time>.json (raw) and .md (decision tables: measured, then projected per profile).
The discovery database is not touched; each run's workspace is deleted afterwards."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psutil  # noqa: E402

from engines.qualifier.core.archive_unpacker import unpack_and_collect_documents  # noqa: E402
from engines.qualifier.core.doc_reader import compute_file_sha256  # noqa: E402
from engines.qualifier.core.engine import PreliminaryVerdict, QualificationEngine  # noqa: E402
from server.core.pipeline import BidPipeline  # noqa: E402
from server.core.registry import INTERNAL_WORKSPACE_PREFIX  # noqa: E402
from server.llm.groq_client import llm_context, llm_settings, model_entry, rate_limiter, resolve_groq_model  # noqa: E402
from server.shared.io import load_yaml_safe  # noqa: E402

STAGES = ("collect", "read", "preliminary", "gate1")
DOC_EXTS = {".pdf", ".docx", ".xlsx", ".csv", ".zip", ".rar", ".7z", ".png", ".jpg", ".jpeg", ".txt", ".md"}
# Groq list price for qwen/qwen3.6-27b as published by price trackers (Dec 2026); config.yaml llm.catalog wins when set
ASSUMED_PRICE = {"input": 0.60, "output": 3.00}
WORKING_DAYS_PER_MONTH = 22


# ------------------------------------------------------------------------------------------------- resource sampling

class TreeSampler:
    """Samples this process and its children (page-scan processes) every `interval` s: memory, CPU time, free RAM.
    `mark(stage)` starts a stage window; `close(stage)` returns that window's numbers."""

    def __init__(self, interval: float = 0.25) -> None:
        self.proc = psutil.Process()
        self.interval = interval
        self.cpu_by_pid: Dict[int, float] = {}
        self.lock = threading.Lock()
        self.windows: Dict[str, Dict[str, float]] = {}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _cpu_total(self) -> float:
        return sum(self.cpu_by_pid.values())

    def _sample(self) -> None:
        try:
            procs = [self.proc] + self.proc.children(recursive=True)
        except psutil.Error:
            procs = [self.proc]
        rss = 0.0
        for p in procs:
            try:
                with p.oneshot():
                    rss += p.memory_info().rss
                    t = p.cpu_times()
                    self.cpu_by_pid[p.pid] = max(self.cpu_by_pid.get(p.pid, 0.0), t.user + t.system)
            except psutil.Error:
                continue
        free = psutil.virtual_memory().available
        with self.lock:
            for w in self.windows.values():
                if w.get("open"):
                    w["peak_rss"] = max(w["peak_rss"], rss)
                    w["min_free"] = min(w["min_free"], free)
                    w["procs"] = max(w["procs"], len(procs))

    def _run(self) -> None:
        while not self._stop.is_set():
            self._sample()
            time.sleep(self.interval)

    def mark(self, stage: str) -> None:
        self._sample()
        with self.lock:
            self.windows[stage] = {"open": 1, "t0": time.monotonic(), "cpu0": self._cpu_total(), "peak_rss": 0.0,
                                   "min_free": float("inf"), "procs": 0}

    def close(self, stage: str) -> Dict[str, float]:
        self._sample()
        with self.lock:
            w = self.windows[stage]
            w["open"] = 0
            return {"wall_s": time.monotonic() - w["t0"], "cpu_s": self._cpu_total() - w["cpu0"],
                    "peak_rss_mb": w["peak_rss"] / 2**20, "min_free_ram_gb": w["min_free"] / 2**30,
                    "processes": int(w["procs"])}

    def stop(self) -> None:
        self._stop.set()


# ------------------------------------------------------------------------------------------------- tender inputs

@dataclass
class Tender:
    name: str
    archive: Path
    title: str
    files: List[Path]
    golden: Optional[Dict[str, Any]] = None


def _archive_of(path: Path) -> Path:
    path = path.resolve()
    folder = path if path.is_dir() else path.parent
    return folder.parent if folder.name == "files" else folder


def resolve_tender(spec: str) -> Tender:
    golden_file = ROOT / "tests" / "golden" / f"{spec}.json"
    golden = json.loads(golden_file.read_text(encoding="utf-8")) if golden_file.is_file() else None
    archive = _archive_of(ROOT / golden["files"][0]) if golden else _archive_of(Path(spec))
    record = json.loads((archive / "tender_record.json").read_text(encoding="utf-8")) if (archive / "tender_record.json").is_file() else {}
    files_dir = archive / "files" if (archive / "files").is_dir() else archive
    files = sorted(p for p in files_dir.iterdir() if p.is_file() and p.suffix.lower() in DOC_EXTS and p.stat().st_size > 0)
    if not files:
        raise SystemExit(f"No tender files in {files_dir}")
    return Tender(spec if golden else archive.name, archive, str(record.get("title") or archive.name), files, golden)


def clear_reading_cache(files: List[Path]) -> int:
    """Deletes the shared reading cache of these files (a cold, first read). Returns folders removed."""
    q_cfg = load_yaml_safe(ROOT / "engines" / "qualifier" / "config" / "settings.yaml")
    cache_root = ROOT / str((q_cfg.get("doc_reader") or {}).get("cache_dir") or "engines/qualifier/data/.cache")
    removed = 0
    for f in files:
        for folder in cache_root.glob(f"*_{compute_file_sha256(f)[:10]}"):
            shutil.rmtree(folder, ignore_errors=True)
            removed += 1
    return removed


# ------------------------------------------------------------------------------------------------- AI usage

def _ledger_path() -> Path:
    return ROOT / str(llm_settings(ROOT)["limits"].get("ledger") or "workspaces/_runtime_logs/llm_calls.jsonl")


def _ledger_rows_since(offset: int) -> List[Dict[str, Any]]:
    path = _ledger_path()
    if not path.is_file():
        return []
    with path.open("rb") as fh:
        fh.seek(offset)
        return [json.loads(line) for line in fh.read().decode("utf-8", errors="replace").splitlines() if line.strip()]


def _stage_of(row: Dict[str, Any]) -> str:
    step = str(row.get("step") or "")
    return "read" if step == "read" else "preliminary" if step == "preliminary_verdict" else "gate1"


def ai_usage(rows: List[Dict[str, Any]], price: Dict[str, float]) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for r in rows:
        u = out.setdefault(_stage_of(r), {"calls": 0, "input": 0, "output": 0, "wait_s": 0.0, "latency_s": 0.0, "retries": 0})
        u["calls"] += 1
        u["input"] += int(r.get("prompt_tokens") or 0)
        u["output"] += int(r.get("completion_tokens") or 0)
        u["wait_s"] += int(r.get("waited_ms") or 0) / 1000
        u["latency_s"] += int(r.get("latency_ms") or 0) / 1000
        u["retries"] += int(r.get("retries") or 0)
    for u in out.values():
        u["cost_usd"] = (u["input"] * price["input"] + u["output"] * price["output"]) / 1e6
    return out


# ------------------------------------------------------------------------------------------------- one run

def run_tender(tender: Tender, *, cold: bool, sampler: TreeSampler, price: Dict[str, float]) -> Dict[str, Any]:
    bench_id = f"{INTERNAL_WORKSPACE_PREFIX}{tender.name.lower().replace('_', '-')[:40]}-{int(time.time())}"  # hidden from the bid list
    ws = ROOT / "workspaces" / bench_id
    ledger_offset = _ledger_path().stat().st_size if _ledger_path().is_file() else 0
    stages: Dict[str, Dict[str, Any]] = {}
    events: Dict[str, Any] = {"pages_read": 0}
    unpack_dir = Path(tempfile.mkdtemp(prefix="qbench_"))
    try:
        cache_cleared = clear_reading_cache(tender.files) if cold else 0
        t_start = time.monotonic()

        sampler.mark("collect")
        unpacked = unpack_and_collect_documents(tender.files, extract_root=unpack_dir)
        files = list(unpacked.files) or tender.files
        stages["collect"] = sampler.close("collect")

        preliminary: Dict[str, Any] = {}
        prelim = PreliminaryVerdict.create(ROOT, title=tender.title, on_result=lambda res: preliminary.setdefault(
            "first", {**res, "at_s": time.monotonic() - t_read}) if not res.get("error") else preliminary.setdefault("error", res))

        def on_event(kind: str, data: Dict[str, Any]) -> None:
            if kind == "page_read":
                events["pages_read"] += 1
            if kind == "priority_ready":
                events.setdefault("priority_ready_s", time.monotonic() - t_read)
            if prelim is not None:
                prelim.on_event(kind, data)

        sampler.mark("read")
        t_read = time.monotonic()
        with llm_context(rfp_id=bench_id):
            BidPipeline(root_dir=ROOT).create_workspace(rfp_id=bench_id, input_files=files, on_event=on_event)
        stages["read"] = sampler.close("read")

        sampler.mark("gate1")
        usage: Dict[str, Any] = {}
        with llm_context(rfp_id=bench_id):
            result = QualificationEngine(ROOT).run(bench_id, usage_acc=usage)
        stages["gate1"] = sampler.close("gate1")
        total_s = time.monotonic() - t_start
        if prelim is not None:
            prelim.close()

        report = json.loads((ws / "artifacts" / "01_qualification.json").read_text(encoding="utf-8"))
        capture = json.loads((ws / "evidence" / ".reader_cache" / "capture_report.json").read_text(encoding="utf-8")) \
            if (ws / "evidence" / ".reader_cache" / "capture_report.json").is_file() else {"documents": []}
        pages = sum(int(d["summary"].get("pages") or 0) for d in capture["documents"])
        routes = {k: sum(int(d["summary"].get(k) or 0) for d in capture["documents"])
                  for k in ("code_pages", "reviewed_pages", "transcribed_pages")}
        ai = ai_usage([r for r in _ledger_rows_since(ledger_offset)
                       if r.get("rfp_id") == bench_id or (r.get("step") == "preliminary_verdict" and r.get("document") == tender.title)],
                      price)
        score = None
        if tender.golden:
            sys.path.insert(0, str(ROOT / "tests" / "golden"))
            from score import score_qualification  # type: ignore  # noqa: E402
            score = score_qualification(tender.golden, report)
        first = preliminary.get("first") or {}
        extraction = report["key_facts_and_figures"].get("extraction") or {}
        return {
            "tender": tender.name, "title": tender.title, "cold": cold, "cache_folders_cleared": cache_cleared,
            "documents": len(files), "pages": pages, "routes": routes,
            "verdict": result.recommendation, "requirements": result.mandatory_count + result.desirable_count,
            "mandatory": result.mandatory_count, "windows": extraction.get("windows"),
            "total_s": total_s, "time_to_preliminary_s": first.get("at_s"), "preliminary_verdict": first.get("verdict"),
            "stages": stages, "ai": ai, "golden": score,
            "gate1_phases_s": {p["phase"]: p["duration_ms"] / 1000 for p in (result.execution_telemetry.get("phases") or [])},
        }
    finally:
        shutil.rmtree(ws, ignore_errors=True)
        shutil.rmtree(unpack_dir, ignore_errors=True)


# ------------------------------------------------------------------------------------------------- report

def _fmt(v: Any, digits: int = 1) -> str:
    if v is None or v == "":
        return "—"
    if isinstance(v, float):
        return f"{v:,.{digits}f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def _table(headers: List[str], rows: List[List[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(_fmt(c) if not isinstance(c, str) else c for c in row) + " |" for row in rows]
    return "\n".join(lines)


def _totals(run: Dict[str, Any]) -> Dict[str, float]:
    t = {"calls": 0, "input": 0, "output": 0, "cost_usd": 0.0, "wait_s": 0.0}
    for u in run["ai"].values():
        for k in t:
            t[k] += u.get(k, 0)
    return t


def _cpu_name() -> str:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    except Exception:
        return platform.processor() or platform.machine()


def environment(price: Dict[str, float], price_source: str) -> Dict[str, Any]:
    settings = llm_settings(ROOT)
    profile_name = str((load_yaml_safe(ROOT / "config.yaml").get("system") or {}).get("environment") or "local")
    model = resolve_groq_model(ROOT, "gate1_qualifier", "qwen/qwen3.6-27b")
    limiter = rate_limiter(ROOT, model)
    vm = psutil.virtual_memory()
    freq = psutil.cpu_freq()
    return {
        "machine": _cpu_name(), "os": f"{platform.system()} {platform.release()}",
        "cores_physical": psutil.cpu_count(logical=False), "cores_logical": psutil.cpu_count(logical=True),
        "cpu_mhz": round(freq.max) if freq else None, "ram_gb": round(vm.total / 2**30, 1),
        "ram_free_gb_at_start": round(vm.available / 2**30, 1), "profile": profile_name, "tier": settings["tier"],
        "max_parallel_calls": settings["max_parallel_calls"], "max_scan_workers": settings.get("max_scan_workers", 1),
        "model": model, "tpm_limit_seen": limiter.limit_tokens, "price_per_million": price, "price_source": price_source,
        "safety_margin": float(settings["limits"].get("safety_margin", 0.15)),
        "otpm_limit": int(((model_entry(ROOT, model).get("limits") or {}).get(settings["tier"]) or {}).get("otpm") or 0),
    }


def projections(runs: List[Dict[str, Any]], env: Dict[str, Any]) -> List[List[Any]]:
    """Estimated end-to-end minutes per profile in config.yaml: each stage takes the longest of its CPU work spread
    over the profile's scan processes, its AI calls spread over the profile's parallel calls, and its tokens at the
    per-minute token limit (minus the safety margin). A lower bound: queueing and long single calls add to it."""
    cfg = load_yaml_safe(ROOT / "config.yaml")
    tpm = float(env["tpm_limit_seen"] or 250000) * (1 - env["safety_margin"])
    otpm = float(env.get("otpm_limit") or 0) * (1 - env["safety_margin"])
    rows = []
    for name, prof in (cfg.get("profiles") or {}).items():
        par = int(prof.get("max_parallel_calls") or 2)
        workers = int(prof.get("max_scan_workers") or 1)
        cells = [name, f"{par} calls / {workers} scan proc."]
        for run in runs:
            est = 0.0
            for stage in ("collect", "read", "gate1"):
                s, u = run["stages"].get(stage, {}), run["ai"].get(stage, {})
                tokens = u.get("input", 0) + u.get("output", 0) + (run["ai"].get("preliminary", {}).get("input", 0) if stage == "read" else 0)
                output = u.get("output", 0) + (run["ai"].get("preliminary", {}).get("output", 0) if stage == "read" else 0)
                est += max(s.get("cpu_s", 0) / max(1, workers) if stage == "read" else s.get("wall_s", 0) if stage == "collect" else 0,
                           u.get("latency_s", 0) / max(1, par), tokens / (tpm / 60), output / (otpm / 60) if otpm else 0)
            cells.append(f"{est / 60:.1f} min")
        rows.append(cells)
    return rows


def write_report(runs: List[Dict[str, Any]], env: Dict[str, Any], out: Path,
                 failures: Optional[List[Dict[str, str]]] = None) -> str:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    md = [f"# Qualify benchmark — {stamp}", "",
          "From the discovery archive to a GO / NO-GO. Measured on this machine, one run per row; projections at the end. "
          "Cold = first read of the tender (reading cache cleared); warm = pages already read (re-qualify).", ""]

    md += ["## Machine and settings", "", _table(["Item", "Value"], [
        ["Machine", f"{env['machine']} · {env['cores_physical']} cores / {env['cores_logical']} threads · {env['ram_gb']} GB RAM "
                    f"({env['ram_free_gb_at_start']} GB free at start)"],
        ["OS", env["os"]],
        ["Profile", f"{env['profile']} · Groq tier {env['tier']} · {env['max_parallel_calls']} parallel AI calls · "
                    f"{env['max_scan_workers']} page-scan processes"],
        ["Model", f"{env['model']} · per minute: {_fmt(env['tpm_limit_seen'])} tokens (seen), "
                  f"{_fmt(env.get('otpm_limit') or None)} output tokens (catalog)"],
        ["Price", f"${env['price_per_million']['input']:.2f} input / ${env['price_per_million']['output']:.2f} output per million tokens "
                  f"({env['price_source']})"],
    ]), ""]

    md += ["## Result per tender", "", _table(
        ["Tender", "Mode", "Docs · pages", "Total", "Preliminary at", "Verdict", "Requirements", "AI calls", "Tokens in / out",
         "Cost", "Peak RAM", "Golden: mandatory · facts"],
        [[r["tender"], "cold" if r["cold"] else "warm", f"{r['documents']} · {r['pages']}", f"{r['total_s'] / 60:.1f} min",
          f"{r['time_to_preliminary_s']:.0f} s ({r['preliminary_verdict']})" if r["time_to_preliminary_s"] else "—",
          r["verdict"], r["requirements"], _totals(r)["calls"],
          f"{_totals(r)['input'] / 1000:,.0f}k / {_totals(r)['output'] / 1000:,.0f}k", f"${_totals(r)['cost_usd']:.3f}",
          f"{max(s['peak_rss_mb'] for s in r['stages'].values()):,.0f} MB",
          f"{r['golden']['mandatory_recall']:.0%} · {r['golden']['key_facts_right']:.0%}" if r.get("golden") else "—"]
         for r in runs]), ""]

    md += ["## Where the time goes (per stage)", "",
           "CPU use = CPU seconds ÷ (wall seconds × logical cores). Wait = time AI calls were held by the rate limiter.", ""]
    stage_rows = []
    for r in runs:
        for stage in ("collect", "read", "gate1"):
            s, u = r["stages"].get(stage, {}), r["ai"].get(stage, {})
            if stage == "read" and r["ai"].get("preliminary"):
                p = r["ai"]["preliminary"]
                u = {k: u.get(k, 0) + p.get(k, 0) for k in ("calls", "input", "output", "wait_s", "cost_usd")}
            cpu_pct = s.get("cpu_s", 0) / max(0.001, s.get("wall_s", 0) * env["cores_logical"]) * 100
            stage_rows.append([r["tender"] + (" (cold)" if r["cold"] else ""), stage, f"{s.get('wall_s', 0):.1f} s",
                               f"{s.get('cpu_s', 0):.1f} s", f"{cpu_pct:.0f}%", f"{s.get('peak_rss_mb', 0):,.0f} MB",
                               f"{s.get('min_free_ram_gb', 0):.1f} GB", u.get("calls", 0),
                               f"{u.get('input', 0) / 1000:,.1f}k", f"{u.get('output', 0) / 1000:,.1f}k",
                               f"{u.get('wait_s', 0):.1f} s", f"${u.get('cost_usd', 0):.4f}"])
    md += [_table(["Tender", "Stage", "Wall", "CPU", "CPU use", "Peak RAM", "Min free RAM", "AI calls", "Tokens in",
                   "Tokens out", "Wait", "Cost"], stage_rows), ""]

    md += ["## Unit figures", "", _table(
        ["Tender", "Pages: code / review / transcribe", "Read s per page", "Read tokens per page", "Gate 1 phases (s)",
         "Cost per page"],
        [[r["tender"] + (" (cold)" if r["cold"] else ""),
          f"{r['routes']['code_pages']} / {r['routes']['reviewed_pages']} / {r['routes']['transcribed_pages']}",
          f"{r['stages']['read']['wall_s'] / max(1, r['pages']):.2f}",
          f"{(r['ai'].get('read', {}).get('input', 0) + r['ai'].get('read', {}).get('output', 0)) / max(1, r['pages']):,.0f}",
          " · ".join(f"{k} {v:.0f}" for k, v in r["gate1_phases_s"].items() if v >= 1),
          f"${_totals(r)['cost_usd'] / max(1, r['pages']):.4f}"] for r in runs]), ""]

    tpm_eff = float(env["tpm_limit_seen"] or 250000) * (1 - env["safety_margin"])
    otpm_eff = float(env.get("otpm_limit") or 0) * (1 - env["safety_margin"])
    md += ["## Capacity and monthly cost", "",
           f"Bids per hour = the tighter of: tokens per minute the key allows ({_fmt(env['tpm_limit_seen'])}) ÷ tokens per bid, "
           f"and output tokens per minute ({_fmt(env.get('otpm_limit') or None)}) ÷ output tokens per bid; both less the "
           f"{env['safety_margin']:.0%} margin. The AI key is the shared limit: bids run one after another. "
           f"Monthly cost at 20 bids a day, {WORKING_DAYS_PER_MONTH} working days.", "", _table(
               ["Tender", "Tokens per bid", "Bids per hour (token limit)", "Cost per bid", "20 bids/day: tokens per day",
                "20 bids/day: cost per month"],
               [[r["tender"] + (" (cold)" if r["cold"] else ""), f"{(_totals(r)['input'] + _totals(r)['output']) / 1000:,.0f}k",
                 f"{min(tpm_eff * 60 / max(1, _totals(r)['input'] + _totals(r)['output']), otpm_eff * 60 / max(1, _totals(r)['output']) if otpm_eff else 1e9):.1f}",
                 f"${_totals(r)['cost_usd']:.3f}",
                 f"{20 * (_totals(r)['input'] + _totals(r)['output']) / 1e6:.1f} M",
                 f"${20 * WORKING_DAYS_PER_MONTH * _totals(r)['cost_usd']:,.2f}"] for r in runs]), ""]

    md += ["## Projected end-to-end time per profile (estimate)", "",
           "From the measured CPU seconds, AI call times and tokens above, re-spread over each profile's scan processes "
           "and parallel calls, capped by the per-minute token and output-token limits (the output limit applies to every "
           "profile alike: it belongs to the Groq key, not the machine). A lower bound: treat ±30%. The profile's machine "
           "must have the cores for its scan processes.", "",
           _table(["Profile", "Concurrency"] + [r["tender"] + (" (cold)" if r["cold"] else "") for r in runs],
                  projections(runs, env)), ""]
    if failures:
        md += ["## Runs that failed", "", _table(["Tender", "Mode", "Error"],
                                                 [[f["tender"], f["mode"], f["error"]] for f in failures]), ""]
    text = "\n".join(md) + "\n"
    out.with_suffix(".md").write_text(text, encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps({"environment": env, "runs": runs}, indent=2, default=str), encoding="utf-8")
    return text


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tender", action="append", required=True, help="golden-set name or discovery archive folder")
    ap.add_argument("--cold", action="store_true", help="clear the reading cache first (a first read of the tender)")
    ap.add_argument("--warm", action="store_true", help="also run each tender again with its pages cached")
    args = ap.parse_args()

    model = resolve_groq_model(ROOT, "gate1_qualifier", "qwen/qwen3.6-27b")
    catalog = model_entry(ROOT, model).get("price_per_million") or {}
    if float(catalog.get("input") or 0) > 0:
        price, source = {"input": float(catalog["input"]), "output": float(catalog["output"])}, "config.yaml llm.catalog"
    else:
        price, source = dict(ASSUMED_PRICE), "assumed: Groq list price per price trackers, Dec 2026; set llm.catalog to override"
    tenders = [resolve_tender(t) for t in args.tender]
    env = environment(price, source)  # free RAM as the runs start
    out_dir = ROOT / "benchmarks" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"qualify_{datetime.now().strftime('%Y%m%d_%H%M')}"
    sampler = TreeSampler()
    runs: List[Dict[str, Any]] = []
    failures: List[Dict[str, str]] = []
    try:
        for tender in tenders:
            for cold in ([True] if args.cold else []) + ([False] if args.warm or not args.cold else []):
                mode = "cold" if cold else "warm"
                print(f"[bench] {tender.name}: {mode} …", flush=True)
                try:
                    runs.append(run_tender(tender, cold=cold, sampler=sampler, price=price))
                except Exception as exc:  # one failed run is reported; the others still run
                    failures.append({"tender": tender.name, "mode": mode, "error": f"{type(exc).__name__}: {exc}"[:400]})
                    print(f"[bench] {tender.name}: {mode} FAILED: {failures[-1]['error']}", flush=True)
                    continue
                r = runs[-1]
                print(f"[bench] {tender.name}: {r['total_s']:.0f} s, {r['verdict']}, {_totals(r)['calls']} calls, "
                      f"${_totals(r)['cost_usd']:.3f}", flush=True)
                env["tpm_limit_seen"] = environment(price, source)["tpm_limit_seen"]
                write_report(runs, env, out, failures)  # partial results survive a later failure
    finally:
        sampler.stop()
    env["tpm_limit_seen"] = environment(price, source)["tpm_limit_seen"]  # learned from Groq during the runs
    print(write_report(runs, env, out, failures))
    print(f"[bench] written: {out.with_suffix('.md')}")
    return 1 if failures and not runs else 0


if __name__ == "__main__":
    os.environ.pop("PYTEST_CURRENT_TEST", None)
    raise SystemExit(main())
