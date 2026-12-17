# Benchmarks

Harness and task suites arrive with their features (plan.md section 10). Summaries go to `docs/benchmarks.md`; raw JSONL goes to `bench/results/` (gitignored).

`make bench` currently runs the F090 L1 micro-bench `bench/warm_l1.py` (ttft warm vs cold over an in-process Unix-socket server, offline) and writes `bench/results/warm.json`. Recorded, not asserted: thresholds arrive with the harness (F099/F100).
