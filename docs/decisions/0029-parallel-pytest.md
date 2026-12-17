# 0029: Parallel pytest with pytest-xdist, plus a serial timing pass

**Status:** accepted (tooling, 2026-12-17; parallel pytest approved by the human, launch.md R2)

**Context.** The Python suite (~9,700 tests) took 139–152 s uncontended on one core and ~230 s on a loaded
machine (backlog, 2026-12-17), over the workflow's 2-minute budget (workflow.md step 5, launch R2). Most
tests are independent and CPU-bound, so running them on several processes is the cheapest cut that keeps
every test. About 45 tests assert a wall-clock budget or bound (micro-benchmarks, linear-scaling ratios,
"cancel is bounded" checks); those must not share the CPU with busy workers, or they flake.

**Decision.**

- **Dependency:** `pytest-xdist==3.9.0` (dev group, exact pin; brings `execnet==2.1.2` via the lockfile).
  3.9.0 (2026-12-08) is the latest release on PyPI and the first to list Python 3.14 support; it requires
  `pytest>=7`, and we pin 9.2.0. Docs: https://pytest-xdist.readthedocs.io/en/stable/ (distribution modes:
  https://pytest-xdist.readthedocs.io/en/stable/distribution.html, changelog:
  https://pytest-xdist.readthedocs.io/en/stable/changelog.html). PyPI: https://pypi.org/project/pytest-xdist/3.9.0/
- **`make test` runs pytest in two passes:**
  1. `pytest -n auto --dist worksteal -m "not timing"`: everything except the timing tests on xdist
     workers. `-n auto` is the physical core count (11 here); override with `make test PYTEST_WORKERS=4`.
  2. `pytest -p no:xdist -m timing`: the timing tests in one process, after the workers are gone.

  Both passes always run and either one failing fails the target. The two passes together select exactly
  the full suite (`not timing` + `timing`).
- **`make test-serial`** runs the whole suite in one process with xdist disabled (`-p no:xdist`): the
  fallback for bisecting an order or isolation problem, and the reference for equivalence checks.
- **The `timing` marker** (registered in pyproject; `--strict-markers` is on) goes on every test that reads
  a clock, either itself or through a module-level helper.
  - `tests/guardrails/test_timing_marks.py` enforces it with an AST scan, so a new wall-clock test can't
    silently land in the parallel pass.
  - A clock read is any `.time()`, `.monotonic()` or `.perf_counter()` call (or its `_ns` variant), whatever
    the receiver: `time.`, `import time as t`, or `loop.time()`. A call to a name brought in with
    `from time import …` counts too.
  - Some tests read a clock but put no upper bound on real time: a lower bound only, a fake clock with the
    same method name, or type and ordering checks. These are listed in the guardrail's `EXEMPT` map, each
    with its reason. There are 8 today. A further check fails if an entry no longer reads a clock.
- **The offline guard runs in every worker.** `-p offline_guard` is in `addopts`, and each xdist worker is a
  full pytest session, so `pytest_configure` installs the guard there before collection.
  `tests/guardrails/test_offline_guard.py` checks it: an inner run with `-n 2 --dist each` must report the
  guard active and TCP refused in both `gw0` and `gw1`, and an import-time connect still fails under xdist.
  Without the plugin the same check fails (negative control run by hand).

**Why a separate serial pass, not `xdist_group` + `--dist loadgroup`.** A group pins tests to one worker,
but the other workers keep running beside it, so the timing tests would still share the CPU with them. That
is exactly what makes them flaky. A serial pass after the parallel one gives them the machine to themselves
(apart from other agents, which the tests already tolerate with best-of-N and ratio checks). It costs one
extra collection, about 12–14 s here, which the measurements below include.

**Why `worksteal`.** Measured on the same tree, `-n auto`: `load` took 71–97 s for the parallel pass,
`loadfile` 85 s, and `worksteal` 38–55 s. Durations vary a lot (pytester subprocess runs and e2e tests take
seconds, most tests take microseconds); `worksteal` moves pending tests from busy workers to idle ones, so
the run ends with less of a tail. Fixed caps did not help (`-n 6` 81 s, `-n 8`
76 s, with `load`).

**Measurements.** Apple Silicon Mac, 11 cores (5 performance + 6 efficiency), Python 3.14.3, pytest
9.2.0, pytest-xdist 3.9.0. Other agents were building and testing at the same time (1-minute load average
17–114 during the runs), so each number is one wall time and the best is the fairest comparison. The pytest
commands are exactly the Makefile's, without the hc-client build.

| Run | Wall time (s) | Result |
|---|---|---|
| Serial, `make test-serial` (5 runs) | 236.6, 266.7, 244.5, 233.5, 208.6 (best 208.6) | 9,670 passed each time |
| Parallel, `make test` (worksteal, final code, 3 runs) | 52.8, 56.0, 52.6 (best 52.6) | 9,625 + 45 timing passed |
| of which the parallel pass / the timing pass | 38.4–40.7 / 12.4–13.6 | |
| Parallel, `--dist load` (2 runs) | 84.8, 111.8 | all passed |
| Parallel, `--dist loadfile` | 98.1 | all passed |
| `-n 6` / `-n 8`, `--dist load` | 94.5 / 91.8 | all passed |

So the brain tests take ~53 s instead of ~210 s on the same loaded machine, about 4x faster, inside the
2-minute budget. Equivalence: `pytest --collect-only` with and without the `-m` split gives the same 9,670
node ids (9,625 + 45, no overlap). Every run passed with no skips (`-rs` showed none) and no xfails.
One earlier parallel run (before the hostile-text change below) failed only the restored 5 ms hostile-text
budget, in the serial timing pass at load average ~100.

**Test bug found and fixed.** Commit 195bf13 turned three `test_table.py` budget assertions into
`assert min(times)  # best run: ... < 0.005`: the comparison ended up inside the comment, so the tests
asserted only that a duration was non-zero. The 400-row and 1,000-row tests assert `min(times) < 0.005`
again (the original 5 ms budget, best of N; they take ~0.45 ms). The hostile-text test takes ~4.4 ms on a
quiet machine, so 5 ms has no headroom and failed at load ~100. It now checks what `test_fence` checks for
the same 5 ms target (a benchmark number, not a unit-test assertion):
- linear scaling: 1,600 rows take less than 8x the time of 400 rows, with the runs interleaved and the best
  of 10 taken for each size;
- a 50 ms backstop.

All three run in the timing pass.

**Evaluator follow-up.** `test_pool_drain` and `test_pool_warm` assert tight upper bounds with `loop.time()`,
which the first scan missed. They are now marked `timing`, and the scan now catches every form listed above.
After the rebase onto F138, the suite has 10,125 tests, 47 of them `timing`. No isolation bug showed up under xdist: tests already use
`tmp_path`/`short_tmp`, per-run `--basetemp`, and `monkeypatch` for env.

**Consequences.** `make test` is roughly 3–4x faster on this machine. A test that depends on running after
another test in the same process will now fail intermittently; `make test-serial` is the way to tell. The
2-minute budget itself is unchanged.
