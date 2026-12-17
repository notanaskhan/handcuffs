# Batch A record (2026-12-17; automated parts run by the main session, human present)

Environment: macOS 27.2, CLT 27.3. Stage Manager turned off by the human before the focus checks. Load average 13–48 during the run, so timings are pessimistic. Key loaded from Keychain item `handcuffs-anthropic` into each process only, never printed. Routing: anthropic `claude-sonnet-5-5`.

| Check | Result |
|---|---|
| 0.2 build | `make test` 0. `make fixture` failed once on codesign detritus (iCloud provenance xattr), passed on retry. ElectronLike and hc-bring-check built. |
| 1 F093 stt | Not run (assets not installed; optional). |
| 2 F029 observe | Exit 0 (name and bundle id). Fenced table; password `secure (redacted)`. Walk 63 / 110 / 88 ms (< 300 ✓). Odd data: rows show `disabled`, cells `focused`, Increment role `unknown` (to investigate). |
| 3 Reach.check | `reach ok`, 87 / 82 / 83 / 91 ms (debug build, loaded) vs < 20 ms target. **Re-measure** on a release build with a quiet machine. |
| 4 concurrent | **BUG:** the losing run crashes with an unhandled `FileExistsError` traceback at socket bind (server.py `start`), exit 1, instead of exit 7 "another brain is already running". 4 of 4 tries. Fails safe (no second brain). |
| 4 Ctrl-C observe | Too fast at 50 ms. A SIGINT at 30 ms (during imports) prints a raw KeyboardInterrupt traceback, exit −2 (LOW). |
| 5 reach lines | Minimized → "FixtureApp's window is minimized.", exit 4 ✓ (2/2). Full screen: n/a (FixtureApp has no full-screen button). Other Space → "isn't reachable right now (another Space, minimized, or several instances).", exit 4 ✓ (2/2). **Stage Manager strip: BUG**: FixtureApp in the strip (human confirmed) reads `reach ok`, exit 0, walked. CG on-screen window is a 95×115 thumbnail at x −177, while AX reports 900×732 at (51,207). Fix in progress (fix-off-stage). F052 live runs wait on it. FixtureApp not running → "FixtureApp is not running.", exit 4 ✓. One transient "isn't reachable" while visible, cleared on recheck. |
| 6.0 no routing | Exit 9 ✓ |
| 6.2 planning | Header ✓, disclosure ✓ (api.anthropic.com; decisions local; speech local), `[cli · FixtureApp]` on every line ✓, zero acts ✓, exit 0 ✓, canary count 0 ✓, timing lines carry agt_cli and app ✓. Cost ~$0.007. |
| 6.3 refusals | `--live` 13 ✓; self-target (Cursor) 8 ✓; no routing 9 ✓ |
| 6.4 | Tab then Space: Space denied (`deny.secure_field`: focus moved to Password) ✓. Unknown ref: not exercised (the model declined, saying e999 doesn't exist). |
| 6.5 Ctrl-C mid-turn | Exit 130, "hc: interrupted.", no hc-client left, run dir empty ✓ |
| 6.6 detached host | Inconclusive: the detached chain still resolves to Cursor (ran, then exit 4 app not running). |
| All runs | **BUG (F033/F034 integration):** at every normal end the brain SIGTERMs the client, and the client sends `stop{signal}`. The brain logs a spurious `stop` span (outcome stopped) and prints `hc-client: stopped: signal` plus `stopped reply not sent: ConnectionResetError`. |
| 11 F065 responsive | write true ok; rows 5 → 49 → 49; capability partial (t0), partial (2.5 s), **rich (6.0 s)**; one false; held 0 kept 0 after ✓ balanced. **Deviation:** expected `ax_rich` at 2.5 s. |
| 11 F065 inert | write true ok; rows 5/5/5; **ax_partial at 6.0 s** (expected `opaque`, with false sent at the verdict). false sent only at release; held 0 kept 0 ✓ balanced. **Deviation** to investigate. |
| 12 F052 probe | **Verdict: plain works.** from_source ×3: returned=false, never front, restored. plain ×3: front in 53/21/96 ms, home back in 51/41/44 ms, restored=true, late=false. H/T/O: AX saw T every time; NSWorkspace stayed H (stale); window owner T once. Confirms the AX-based frontmost read. No escalation. |

Still needs the human: Part 1 check 5 window arrangements, F093 listen (assets), Part 3 (Terminal Accessibility-off exit 3, grant Terminal, F074 capture), Part 6 (F035 hc-stop-check), the decisions in Part 5, and batch B root subroles.
