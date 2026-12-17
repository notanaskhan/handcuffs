# Benchmarks

This file is the committed record of `make bench` runs (F139, ADR 0026), newest first. Each entry is pasted
from `bench/results/launch.md` after a run.

These are **synthetic, offline numbers on fakes, not real-world benchmarks**. Real-model latency and success
rates come from F100/F073.
- The fake-clock rows are exact.
- The wall-clock rows depend on the machine and its load.

## 2026-12-17 · launch bench (F139)

> Synthetic offline bench on fakes. Not a real-world benchmark: no real model, network or app. Real-model numbers come from F100/F073.

- generated_at: 2026-12-17T11:37:58+00:00
- commit: 908cd23243502b06c7834ba4cfcd55639a2b41d3
- machine: Mac15,6, Apple M3 Pro, 11 cores, arm64
- macOS: 27.2.1
- versions: python 3.14.3, httpx 0.29.0, hc 0.0.0
- profile: local_synthetic (connect_ms 30, first_byte_ms 20); runs 3, rounds 20, samples 20
- load: 1-min 33.8 before, 31.7 after, on 11 cores; warning: machine under load (1-min load 33.8 on 11 cores); wall rows are not comparable. Pause builds and re-run (launch.md R3).

| row | clock | n | p50 ms | p95 ms | spec §7 target (real-world) | note |
|---|---|---|---|---|---|---|
| ttft_cold_fake | fake | 20 | 50.00 | 50.00 | — | = first_byte_ms + connect_ms × new connections; not measured latency |
| ttft_warm_fake | fake | 20 | 20.00 | 20.00 | — | = first_byte_ms + connect_ms × new connections; not measured latency |
| ttft_cold_wall | wall | 20 | 32.45 | 33.12 | — | connect_ms slept, first_byte_ms not slept |
| ttft_warm_wall | wall | 20 | 0.78 | 1.22 | — | connect_ms slept, first_byte_ms not slept; unstable: run p50s 0.78/1.02/1.08 ms |
| stop_handled | wall | 20 | 0.01 | 0.02 | 30 / 50 (stop → no input) | router's own stop span; brain side only; unstable: run p50s 0.02/0.01/0.01 ms |
| stop_drained | wall | 20 | 0.21 | 0.25 | 30 / 50 (stop → no input) | stop received → turn unwound; brain side only |
| dispatch_per_action | wall | 20 | 0.43 | 0.50 | 40 / 80 (overhead per step) | (t10 - t0) / 10; gate + dispatch only, not the F068 loop |
| step_overhead | — | — | — | — | 40 / 80 (overhead per step) | not available yet (needs F068) |
| replay_first_run | — | — | — | — | — | not available yet (needs F150) |
| replay_run | — | — | — | — | — | not available yet (needs F150) |
| replay_model_calls | — | — | — | — | — | not available yet (needs F147 + F150) |

This run was made while other builds were running, which is what the load warning above records. The wall
rows are therefore only indicative. Re-run with builds paused and add the new entry above this one.
