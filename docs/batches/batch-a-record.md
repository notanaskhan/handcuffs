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

## Run by the main session after the human handed over (2026-12-17 afternoon)
| Check | Result |
|---|---|
| 5 Stage Manager strip (with fix-off-stage 0e6816e) | Strip gives "FixtureApp's window isn't showing right now.", exit 4 (3/3) ✓. On stage gives `reach ok`, exit 0 ✓. Back to strip gives exit 4 ✓ |
| F035 6.1 double Esc | A helper brought FixtureApp forward, checked it was frontmost (AXFrontmost), posted Esc ×2 at the session tap, then restored Cursor. Output: `stopped: double_esc (nothing is posted)` ✓. Synthetic Esc counts by design (KeyEventDecoder). A physical key press is not separately verified. |
| F035 6.2 secure input | A helper called EnableSecureEventInput for 3 s: `tap: unhealthy` with the secure-input text, then `tap: ok` ✓ |
| F035 6.4 revoked at start | hc-stop-check run inside an ad-hoc-signed app bundle with no TCC grants (preflight: ax false, listen false): `capabilities: []`, `tap: absent`, a refusal naming Input Monitoring and Accessibility, exit 3 in 4 s ✓. The first attempt hung with no output, most likely the first launch of a new bundle plus buffered output. It didn't recur and no dialog was shown. |
| F035 6.3 revoke mid-run | Not run: it needs Cursor's Input Monitoring revoked and Cursor restarted. |
| F029 Accessibility off (Part 3) | **BUG:** inside the no-grant bundle, `hc observe` printed "isn't reachable right now…", exit 4, instead of the grant-Accessibility message and exit 3. Root cause: RealAXCounter maps only `.apiDisabled` to not-trusted. On macOS 27.2 an untrusted process gets another error, which becomes `axCount = nil`, then `off_space`. Fix queued after fix-off-stage: check AXIsProcessTrusted() when the count fails. |
| F074 capture | Not run: Cursor has no Screen Recording. |
| F093 listen | Not run: needs Dictation assets and speech. |
| F029 Accessibility off, re-check with fix-ax-trust 70e6a3e | No-grant bundle: the grant-Accessibility message, exit 3 ✓ |
| F065 re-check with fix-f065 | Responsive: rich at 2.5 s, false at release, balanced ✓. Inert: opaque at 6.0 s, false at the verdict, balanced ✓ |
| F052 `--live --runs 5` at c7f96a2 (Stage Manager on, home Chrome) | **FAIL (HIGH):** run 1 activated FixtureApp, onStage not met within 300 ms (strip animation), frontmost unknown, restore=left_alone, so the user was stranded in FixtureApp (Chrome restored by hand). Runs 2–5 already_reachable. Sent back to the builder (Rev 7). |
