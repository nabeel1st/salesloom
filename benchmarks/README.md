# Benchmarks

| File | What it measures | Run |
|---|---|---|
| `qualify_bench.py` | A tender from the discovery archive to a GO / NO-GO: time, CPU, memory, AI calls, tokens and cost per stage (collect, read, preliminary verdict, Gate 1), capacity, monthly cost and projected time per profile | `python -m benchmarks.qualify_bench --tender waf --tender <archive folder> --cold --warm` |
| `knowledge_search.py` | Company knowledge search quality (recall, MRR) and latency on labeled queries | `python -m engines.knowledge bench [eval_file]` |

`--tender` takes a golden-set name (`tests/golden/<name>.json`, also scored against its answer key) or a discovery archive
folder (the one holding `tender_record.json`). `--cold` clears the reading cache first (a first read); `--warm` runs
again with the pages cached (a re-qualify). Live runs use the Groq key in `.env` and cost real tokens.

Reports are written to `results/` as `qualify_<date>_<time>.md` (decision tables) and `.json` (raw numbers).
