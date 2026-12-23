"""Company Knowledge Engine CLI.

    python -m engines.knowledge validate [PACK]
    python -m engines.knowledge health   [PACK] [--today YYYY-MM-DD] [--json]
    python -m engines.knowledge build    [PACK] [--force]
    python -m engines.knowledge status
    python -m engines.knowledge search   "QUERY" [--profile internal|external]
    python -m engines.knowledge bench    [EVAL_FILE] [--grid]     search benchmark
    python -m engines.knowledge bench    [EVAL_FILE] --facts      yes/no benchmark (calls the LLM)
"""

from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path
import sys
from typing import List, Optional


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m engines.knowledge")
    parser.add_argument("command", choices=["validate", "health", "build", "status", "search", "bench"])
    parser.add_argument("arg", nargs="?", help="pack file, query or eval file, depending on the command")
    parser.add_argument("--today", type=date.fromisoformat)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--profile", default="internal")
    parser.add_argument("--grid", action="store_true")
    parser.add_argument("--facts", action="store_true", help="bench: requirement -> criteria -> verdict instead of search")
    args = parser.parse_args(argv)

    from engines.knowledge import PackError, build_knowledge, build_status, current_knowledge, health_report, load_pack

    if args.command in ("validate", "health"):
        try:
            pack = load_pack(Path(args.arg) if args.arg else None)
        except PackError as exc:
            for error in exc.errors:
                print("ERROR", error)
            print(f"INVALID: {len(exc.errors)} error(s)")
            return 1
        if args.command == "validate":
            print("VALID")
            return 0
        report = health_report(pack, today=args.today)
        if args.json:
            _print_json(report)
            return 0
        print(f"Health: {report['status'].upper()} | checked {report['checked_on']} | "
              + ", ".join(f"{k}: {v}" for k, v in report["counts"].items()))
        for issue in report["issues"]:
            print(f"  [{issue['severity']:<8}] {issue['pointer'] or '/'}: {issue['message']}")
        return 0
    if args.command == "build":
        result = build_knowledge(Path(args.arg) if args.arg else None, force=args.force, actor="cli")
        _print_json(result)
        return 0 if result["status"] in ("built", "unchanged") else 1
    if args.command == "status":
        _print_json(build_status())
        return 0
    if args.command == "search":
        result = current_knowledge().search(args.arg or "", args.profile)
        for hit in result["results"]:
            print(f"rerank={hit['rerank']}  bm25={hit['bm25']:.2f}  dense={hit['dense']}  {hit['id']}  {hit['title'][:80]}")
        print(f"found={result['found']} degraded={result['degraded']} reranked={result['reranked']}")
        return 0
    from benchmarks.knowledge_search import run_benchmark, run_fact_benchmark

    _print_json(run_fact_benchmark(args.arg) if args.facts else run_benchmark(args.arg, grid=args.grid))
    return 0


if __name__ == "__main__":
    sys.exit(main())
