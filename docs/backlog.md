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
- 2026-12-17 · F139 · The bench AST scan covers only `bench/`, not the test-helper modules the bench imports · Extend the scan to the transitive test helpers, or keep an explicit list.
- 2026-12-17 · F139 / offline guard · The scan misses `_socket`, `os.system`/`popen`/`exec*`/`posix_spawn*`, `asyncio.create_subprocess_*`, `multiprocessing` and `pty`; a raw `_socket` connect reaches the OS (this predates F139) · Add them to FORBIDDEN with planted cases. Consider patching `_socket` in the guard too.
- 2026-12-17 · offline guard · `pytest_unconfigure` empties the whole shared token list · Pop only the token this config installed (`config.stash`).
- 2026-12-17 · fixture build · `make fixture` intermittently fails codesign ("resource fork … detritus") despite `xattr -cr` (iCloud re-adds `com.apple.provenance`) · Retry once inside the script, or build outside iCloud (R14: move the repo).
- 2026-12-17 · F034/F029 · `hc run` against an app that isn't running prints a stray `stopped reply not sent: ConnectionResetError` · Suppress it when the peer already closed.
- 2026-12-17 · F151/F116 · CostMeter keeps every unpriced Estimate (per agent and per job), so memory grows linearly on long sessions with an unpriced decisions model · Keep the first unpriced Estimate per slot plus a count.
- 2026-12-17 · F137 · Inflected or plural grant words ("Allows", "Accepted", "Installing") and lowercase run-ons with unlisted suffixes get a plain allow outside modals · Add end-of-word matching (already proposed).
- 2026-12-17 · F137 · A named control with an innocuous label ("Go", "Sign in with Google") ignores grant-ish near text, so a hostile app can mislabel a granting button · Inherent to label-based gating; documented; revisit with vision.
- 2026-12-17 · F137 · Chrome's permission bubble and the "Open <app>?" external-protocol prompt may report AXStandardWindow · Add both to the batch B root-subrole check.
- 2026-12-17 · offline guard · No test checks that the real socket functions return once the guard depth hits 0 (a mutant that clobbers saved state on a second install survives) · Subprocess test: install, install, uninstall, uninstall, then check the originals are restored.
- 2026-12-17 · F139 · The first docs/benchmarks.md entry was taken at load 33.8 · Re-run `make bench` with builds paused before README cites wall numbers.
- 2026-12-17 · F139 · `rows.passing()` fails open if features.json is unreadable · Fail closed.
- 2026-12-17 · F151 · Nothing pins `_open` inside the try whose finally sets done · AST guardrail or a BaseException-sink test.
- 2026-12-17 · F151 · The printed cost line can omit a still-running abandoned decider (booked unknown only at aclose) · The summary marks pending not-done calls as unknown.
- 2026-12-17 · tests · tests/unit/lang/test_lines.py::test_one_megabyte_of_lines_one_char_at_a_time_is_fast flaked once under load (ratio 1.88/0.17 s, limit 8) · Best-of-N or loosen.
- 2026-12-17 · F137 · Look-alike reading variants are only tested with whole-field labels; removing a single reading survives · Add rows such as "Аllow notifications" (Cyrillic), "AlIow camera" and "AllowCamera".
- 2026-12-17 · F137 · The `check()` error path that returns grant:error is untested · Monkeypatch `_check` to raise and assert always_confirm.grant.
- 2026-12-17 · F137 · First-3 unreadable asks on ordinary English web-dialog buttons outside ENGLISH_UI ("Formatting options", "Schedule send") · Grow ENGLISH_UI from labels gathered in the batch B dialog checks.
- 2026-12-17 · F137 · In a modal, a label whose first 3 tokens are English UI words and whose tail is foreign gets a plain allow ("Use this account Tillåt") · In a modal, treat any unfamiliar token as unreadable when the label is short (≤8 tokens).
- 2026-12-17 · F137 · Browser override wording misses "anyway" variants ("Continue anyway", "Visit site anyway", "Go to site anyway"), "Ignore warning" and "Continue (not recommended)". Cues miss "Dangerous site", "Your connection is not private", "This Connection Is Not Private" and "Potential Security Risk Ahead" · Add "anyway" next to visit/go/continue/open, "ignore warning", and those cue phrases. Priority: do soon after launch-critical (phishing).
- 2026-12-17 · F052 · The bring-forward forbidden-API scan can be dodged (unapplied `activate` method reference, `Selector(`, `class_getInstanceMethod`/`method_getImplementation`/`unsafeBitCast`, `hideOtherApplications`, aliased `ws.open(`) · Add these tokens with planted cases.
- 2026-12-17 · F052 · RealActivator.pair() re-resolves the pid without re-checking bundle id and launch date · Pass the expected identity and compare.
- 2026-12-17 · F052 · `hc-bring-check --live` has no y/N prompt · Optional prompt (dev tool, fixture-only).
- 2026-12-17 · fix-batch-a · A brain crash now looks like a clean EOF to the client, so "lost the brain connection" is no longer printed (release still happens) · Brain sends a goodbye frame before a clean close; the client stays quiet only after it.
- 2026-12-17 · fix-batch-a · lock_run_dir doesn't fstat the locked fd for owner and mode (pre-existing gap; token and peer-uid still stop a takeover) · Require st_uid == getuid() and mode 0700 on the locked fd.
- 2026-12-17 · fix-batch-a · A brain started between the previous brain's rmdir and unlock gets exit 7 instead of retrying · On BlockingIOError, retry if the dir is gone or its inode changed.
- 2026-12-17 · F029 · FixtureApp is reported "isn't reachable" now and then while visible (twice in batch A, under load) · Check whether an AX timeout in Reach.check maps to off_space; distinguish timeout from not-reachable.
