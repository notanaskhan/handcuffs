# Benchmarks

`make bench` runs the F139 minimal launch bench, `bench/launch.py` (docs/sprints/F139.md, ADR 0026).

- **It is synthetic.** It runs offline, on fakes, and is **not a real-world benchmark**. It uses the brain's
  real pool, stop path and gate, against an in-process Unix-socket server, a scripted provider and a fake
  client link. Real-model numbers come from F100/F073.
- **It's offline.** It installs the offline guard itself and checks it before measuring. It reads no keys
  and posts no input: everything runs in Rehearsal on fakes, and there's no `--live` flag.
- **Rows:**
  - cold vs warm time to first token, on the fake clock (exact) and the wall clock (best of 3);
  - the brain stop, handled and unwound;
  - dispatch overhead per action;
  - placeholders for step overhead (F068) and replay (F147/F150).
- **Output:**
  - a table on stdout;
  - `bench/results/launch.json` and `launch.md`, both gitignored.

  The committed record is `docs/benchmarks.md`: paste `launch.md` there after a run with builds paused.
- **Flags:** `--rounds`, `--samples`, `--runs` and `--out`. The bench exits 1 on a structural failure: warm
  not faster than cold, an event after a stop, an act in the dispatch row, or the 60 s timeout.

The full harness (1 and 2 agents, latency profiles, success rates) is F099 and stays deferred.
