# Backlog (LOW findings; non-blocking, per docs/launch.md §6)

One line each: date · feature · finding · suggested fix.

- 2026-12-17 · F035 · The 3×100 concurrency test doesn't catch removal of the monitor lock (ThreadSanitizer does), and nothing catches `endLive` moving under the lock · Run the monitor and gesture tests under `--sanitize=thread` in a make target, and add a re-entering `endLive` test.
- 2026-12-17 · F035 · Revoking Input Monitoring mid-process is covered only by fakes · Batch A Part 6 step 3 records real behaviour.
- 2026-12-17 · F035 · Commit 1e8b536 renamed and reformatted one test in test_link_tap.py without saying so in its message · Cosmetic; no action.
- 2026-12-17 · F035 · A Secure Input stop goes on the wire as `stop{permission_lost}` ("the stop gesture stopped working") · Revisit with the menu-bar Stop (ADR 0020).
- 2026-12-17 · F035 · A flapping tap (repeated tapDisabledByTimeout, re-enabled each time) never reports unhealthy · Count disables per time window (also in the F036 notes).
- 2026-12-17 · suite · The full pytest run is over the 2-minute budget (139–152 s uncontended) · Launch R2 gardening: `pytest --durations=30`, move slow tests behind `make test-full`.
- 2026-12-17 · F092 · The table_gen-only change in the gate's view check is untested · Add a test where an awaited stage bumps only table_gen and assert a deny.
- 2026-12-17 · tests · Timing-ratio flakes under load (HCProtocolTests LargeArrayTests.uniqueItemsIsLinear, test_spawn_stub token test, test_claims race, test_risk sub-ms) · Rerun once, then file; consider best-of-N.
