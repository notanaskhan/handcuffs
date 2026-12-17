# 0026: Launch bench clocks and outputs

**Status:** accepted (F139, 2026-12-17)

**Context.** F090's test step "L1 bench shows ttft reduction with warm vs cold profile" was tied to the F099
harness, which is deferred (launch.md L11). F139 is a minimal offline `make bench` that has to:
- give numbers that are reproducible within 5% across two runs on the fake clock;
- still measure the real pool, stop and gate code;
- run with the offline guard on, and use no keys.

Contract: docs/sprints/F139.md, rev 2.

**Decision.**

- **Rows are of two kinds: fake and wall.**
  - **Fake rows** price what the real code did. The in-process Unix-socket server advances a shared
    `FakeClock`:
    - by `connect_ms` on the first request of each newly accepted connection;
    - by `first_byte_ms` on each streamed request.

    A turn's fake TTFT is exactly `first_byte_ms + connect_ms × new connections the turn opened`. It's
    deterministic, so two runs agree exactly. It still catches a keep-alive regression: a warm turn that
    reconnects costs as much as a cold one, and `make bench` exits 1.
  - **Wall rows** are `perf_counter_ns` on this machine: TTFT with `connect_ms` really slept, the brain's
    stop, and dispatch per action. They report the best of N runs (the run with the lowest p50), with every
    run's p50 kept. They aren't held to 5%, and no test asserts a wall time (launch R3).
- **The profile:** one fixed profile, `local_synthetic`, with `connect_ms` 30 and `first_byte_ms` 20. Named
  cloud-like and local-like profiles stay F099.
- **Percentiles** are nearest rank: the value at rank ceil(q × n). With n = 20, p50 is the 10th value and
  p95 the 19th.
- **The offline guard is on in `make bench`.**
  - `tests/offline_guard.py` gains `install()`, which returns a token, and `uninstall(token)`. Both are
    nesting-safe: the originals come back only with the last token. It also gains `active()`, an identity
    check.
  - `bench/launch.py` installs the guard before any `hc` import. It checks `active()`, and that two TCP
    connects raise `OfflineError`, then undoes only its own install.
  - A guard failure writes nothing.
  - An AST guardrail keeps secrets, keyring, subprocess, urllib.request, http.client, importlib and env reads
    out of `bench/`. `ctypes` is allowed only in `machine.py`.
- **Outputs:**
  - `bench/results/launch.json` (schema 1) and `launch.md` are gitignored;
  - the committed record is `docs/benchmarks.md`, pasted from `launch.md`;
  - every output carries the label "Synthetic offline bench on fakes. Not a real-world benchmark: …";
  - a failed run writes the JSON with `failed` and no Markdown, so it can't be pasted.
- **Unbuilt rows** (F068 step overhead, and the F147/F150 replay rows) print `not available yet (needs …)`,
  never a number. A test fails once F150 passes while a replay row is still a placeholder.
- **`bench/warm_l1.py` is retired** into `bench/launchbench/rows_warm.py`, together with its tracked
  `warm.json`. `bench/harness.py` stays reserved for F099.

**Consequences.**
- F090's bench step is evidenced by the fake rows: warm 20 ms vs cold 50 ms, and 0 new connections on warm
  turns.
- The numbers are synthetic. Real-model latency stays F100/F073.
- Sub-millisecond wall rows (stop, dispatch) are noisy on a loaded machine. The table flags load and spread
  instead of hiding them.
