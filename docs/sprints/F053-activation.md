# Contract addendum — F053 activation (batch B 2026-12-18: the bring-forward failed safely)

Branch `fix-f053-activation` from main 8a84644. Investigation only: no code yet, nothing run live.

## 1. What happened (batch B record, the timing log, the code path)

- **Setup:** Stage Manager on, FixtureApp in the strip (`off_stage evidence=0`), TextEdit in front. `hc run --live` was
  typed through a pty from Cursor's terminal.
- **Output:** the disclosure line, then `couldn't bring FixtureApp forward (unknown)`, exit 4. TextEdit stayed in
  front, no row was added, no modifiers were held.
- **Timing log** (`~/Library/Logs/handcuffs/timing-20261218.jsonl`; read-only): one span
  `{"span":"bring_forward","app":"dev.hcfixture.FixtureApp","outcome":"failed","focus_change":true,"ms":2059}`,
  right after the turn's observe (53 ms). There is no `bring_back` span, so no hold was ever stored.
- **What that maps to** (`BringForwardService.done`, pinned by `BringForwardServiceTests` "never"):
  - status `failed`, reason `null`, `return_us` 0 is exactly `.timedOut` with `targetFrontUs == nil`;
  - that means the activate call was made and accepted, but the target was never seen in front during the
    wait (800 ms stage cap plus the reads);
  - `focus_change` is true only because an activate call was made (F052's wire rule), not because anything moved.
- **The two lines on screen:**
  - `(unknown)` is the brain printing a `null` reason (`run_text.BF_REFUSED`): not a client code, a wording bug.
  - `hc-client: Live ended` is the client's stderr line from the run's normal end-of-run disarm. It interleaves with
    the brain's stdout; it is not the cause.
- **Offline repro:** the existing fakes already produce this exactly: `FakeActivator` returns `.plain` (accepted) and
  the frontmost never changes. The result is `failed`, `return_us` 0, and the "(unknown)" line. Nothing in our code
  rejected the bring.

## 2. Cause (most likely) and the Apple docs

The SDK 27.3 headers on this Mac:
- **`NSRunningApplication.h`:** `-activateWithOptions:` returns "`YES` if the request to activate was successfully
  *sent*", not that activation happened. `NSApplicationActivateIgnoringOtherApps` is "deprecated in macOS 14 and will
  have no effect".
- **`activateFromApplication:options:`** (macOS 14+): "The other application should call `-yieldActivationToApplication:`
  or equivalent prior to this request being sent."
- **`NSApplication.h` `-yieldActivationToApplication:`** "Explicitly allows another application to make itself active.
  Calling this method will not deactivate the current app, nor will it activate the other app."

The online docs (fetched 2026-12-18) say the same:
- https://developer.apple.com/documentation/appkit/nsrunningapplication/activate(from:options:): "Calling this method
  doesn't guarantee app activation. For cooperative activation, the other application should call `yieldActivation(to:)`
  or equivalent prior to the target application invoking `activate()`."
- https://developer.apple.com/documentation/appkit/nsapplication/yieldactivation(to:)
- https://developer.apple.com/documentation/appkit/nsrunningapplication/activate(options:)

So, since macOS 14, an activation request from a process that isn't the active app may be dropped, and nothing tells
the caller. `hc-client` is a plain tool (no NSApplication, no run loop) and can't yield anything. The active app
(TextEdit) didn't yield either.

**Why it worked before:**
- batch A probe: home was Cursor;
- F052 Rev 7: home was Cursor, 5/5;
- c7f96a2, run 1: home was Chrome, and it activated.

In all of those the command was typed by the human into Cursor's terminal just before the run. In this run the
command came through a pty while TextEdit was active.

**Hypotheses, to be told apart in § 4:**
- **H1 (likely):** the system weighs recent real user activity of the requester's responsible app (Cursor).
  Synthetic pty input, with another app active, gives it no claim.
- **H2:** fix-child-session's `start_new_session=True` changes how the system attributes the spawned client.
- **H3:** the target did come forward, but every frontmost read was unknown for the whole wait (ADR 0024 2b's
  abandoned-read case). Unlikely: the per-app `AXFrontmost` read of the target answers early (Rev 7 evidence), and
  TextEdit was still in front at the end.

## 3. Candidate fixes

| | Change | For | Against |
|---|---|---|---|
| **C0, always** | Honest outcome. A `failed` with no reason prints `macOS didn't bring FixtureApp forward; click FixtureApp once, then run again`. `return_us` is non-null only if the target was seen in front (or a restore activation ran), so `focus_change` and the counter stop counting non-events. | No new API; no false benchmark counts | An amendment to F052's wire rule (Rev 2 item 7) and to ADR 0037 § counting |
| **C1** | A new last ladder rung when the request doesn't land within 150 ms: `AXUIElementSetAttributeValue(appElement(target), kAXFrontmostAttribute, kCFBooleanTrue)`, the Accessibility grant we already hold. The same rung for restoring home. | We are an Accessibility client already; window tools use this attribute; no launch race | ADR 0024 bans `kAXFrontmostAttribute` writes, so this needs an ADR amendment and a human decision. The header doesn't say the attribute is writable. Unmeasured. |
| **C2** | `NSWorkspace.openApplication(at:configuration:)` with `activates = true`, for a running app only (exact pid and launch date checked first). | LaunchServices path; the spike measured `open -b` working | ADR 0024 bans it (it can launch an app that just quit). The docs don't promise it escapes cooperative activation. Slower. |
| **C3** | A documented limitation: the user clicks the app once, then the run continues (reach is ok, no bring needed). | Zero risk | The feature doesn't do its job |

**Recommendation:**
- C0 now, whatever else happens.
- C1 or C2 only after the § 4 probe shows that one of them lands where the plain rung doesn't (human decision; ADR
  0024 amendment).
- C3 is the fallback wording if neither lands.

## 4. Diagnostic probe for the next live sitting (human present, FixtureApp only, nothing else touched)

**Code changes first:** `hc-bring-check --live --probe` gains two forced rungs, probe-only and never used by the
engine: `ax_frontmost` (C1) and `workspace_open` (C2, running app only).

| # | Setup | Measures |
|---|---|---|
| D1 | FixtureApp in the strip, TextEdit clicked in front by the human; the probe started from Cursor's terminal by the human typing | plain / from_source / ax_frontmost / workspace_open, 3× each: landed? |
| D2 | As D1 but Cursor in front | the same; expected: plain lands (batch A) |
| D3 | As D1 but the probe started through a pty (no human keystrokes) | tells H1 apart |
| D4 | `hc run --live` as in batch B with C0 in place, plus a spawn without `start_new_session` (a debug env switch, test builds only) | tells H2 apart |

D1–D3 also record the per-app `AXFrontmost` of the target and of home at every poll (the existing `--trace`), which
settles H3.

## 5. Tests to write first (offline, fakes)

- **Brain:** `failed` with no reason prints the C0 line; no "(unknown)".
- **Client:** an accepted activation that never lands gives `failed` with `return_us` null (C0). An accepted activation
  that lands keeps `return_us` 0, meaning "activated, not restored".
- **Probe:** `ActivationProbe` forces each new rung on its own; the engine's ladder is unchanged until a decision.
- **Guardrails:**
  - `kAXFrontmostAttribute` writes stay banned outside the probe-only rung file (C1 not adopted yet);
  - `NSWorkspace.openApplication` appears only in `LaunchTrust` (F049) and the probe rung.

## 6. Not decided here

Adopting C1 or C2 in the engine (ADR 0024 amendment, human), and any change to the F053 hold semantics.

## 7. Update 2026-12-18: D3 and D4 results, and D5

**Results.**
- **D3** (`hc-bring-check` through a pty, TextEdit in front): plain, ax_frontmost and workspace_open all landed
  3/3; from_source did not. `--runs 3 --trace` came out ok.
- **D4** (`hc run --live`, same setup): failed, with `focus_change: true`.

**What D4's focus_change says.** Under C0, a `failed` bring with `return_us` set comes from only one of these:
- the target was seen in front;
- a restore activation ran (`restored` or `failed`).

Given that TextEdit stayed in front, the likely path is the engine's Rev 7 rule: "an unknown front never stops
the restore". With every frontmost read unknown, it activates home, can't confirm it, and reports
`failed(home_not_restored)`. So in hc-client the frontmost reads may be failing (H3 inside the client), and that
hides whether the target ever came forward.

**Differences between hc-bring-check (works) and hc-client (fails):**

| | hc-bring-check (D3) | hc-client (D4) |
|---|---|---|
| thread | main thread, top-level code | `handcuffs.bring` GCD queue; main parked in `dispatchMain()` |
| session | `script`'s session, a controlling tty | its own session (`start_new_session=True`), no ctty, stdin /dev/null |
| environment | the shell's (`__CFBundleIdentifier`, `XPC_SERVICE_NAME`, …) | `CLIENT_ENV_KEEP` only, plus `HC_*` |
| before the bring | nothing | an observe walk, the stop tap (listen-only CGEventTap) and other AX readers in the same process |
| identity | the same unsigned debug build directory, no Info.plist | the same |
| ladder | the same `RealActivator` (plain first) | the same |

**Built for D5:**
1. **Client:** one `bring_forward` line per engine run in `~/Library/Logs/handcuffs/client-events.jsonl`, with
   codes and numbers only:
   - outcome, rung, activate / target-front / reach / return / total µs, and restore;
   - per-source read counts: per-app target and home yes/no/unknown, and the system-wide target/home/other/unknown.
2. **Tool:** `hc-bring-check --live --runs N [--trace] --queue` runs the engine the way hc-client does (a background
   queue, main parked in `dispatchMain()`). Every run prints the same read counts and the thread it ran on.

## 8. Build notes for the evaluator (2026-12-21, after merging main)

**State of the plan.**

| Item | State |
|---|---|
| C0 honest outcome (brain line, `return_us` only when something moved; ADR 0024/0037 amendments) | built (028360d) |
| Probe-only rungs `ax_frontmost`, `workspace_open` + guardrails (§ 5) | built (028360d) |
| D5 diagnostics (`bring_forward` line in client-events.jsonl, `hc-bring-check --queue`) | built (5846d2d) |
| C0 on F185's `replaced` path (new on main since the addendum) | built now |
| D5 live run (the human) | **not run** |
| C1 / C2 in the engine's ladder | **not built**: human decision + ADR 0024 amendment, waits on D5 |

**Merge of main (182 commits).**
- Conflicts only where F185 added the task `fence` and D5 added `onReport` (gates, wiring, ClientApp, the
  service test rig): both kept. Every engine run is reported before F185's fenced check, so a replaced run is
  still logged.
- `f053-protocol` (v1.5 `hold` / `bring_back`) is on main through the F053 merge; nothing duplicated.
- `hc-bring-check --queue`: main's stricter concurrency warned on the captured closure, so the job goes to
  the queue in an `@unchecked Sendable` box (`QueuedJob`). Only one thread ever runs it.
- F185's `replaced()` used `span.focusChange` for `return_us`, which re-opened the non-event count C0
  closed. It now uses `moved()`, like `done()`. Tests: `TaskCancelBringTests.
  replacedBringThatNeverLandedIsNoFocusChange` (red first) and `replacedBringThatLandedIsAFocusChange`.

**New evidence from main's batch B sitting 3 (2026-12-20, pty-driven, TextEdit home, Stage Manager on).**
- F053 B1 ran 5/5: FixtureApp came forward, and home came back (bring 225–301 ms).
- That build had neither C0 nor D5, so the batch B failure did not reproduce under the same setup.
- B5 (switch to Finder while held) reported `unknown_front` instead of `user_moved`. This fits § 7's reading:
  hc-client's frontmost reads are sometimes unknown. The D5 counts are what settle it.

**Where to look.**
- `app/Sources/HCClient/BringForwardService.swift` (`done`, `moved`, `replaced`)
- `app/Sources/HCClient/ClientEventLog.swift` (`bringLine`)
- `app/Sources/HCReach/BringForwardReads.swift`
- `app/Sources/hc-bring-check/ProbeOnlyRungs.swift` (the only file that makes the probe rungs' calls)
- `brain/hc/session/run_text.py` (`BF_NOT_ACTIVATED`)

**Evaluator FAIL fix (2026-12-22): three surviving mutants now killed.** Main (f0d836c7: F063, F067, F188,
F191, F194) merged first; the only conflict was the progress log.
- S8 `BringForwardEventTests.aRunTheFenceEndsIsStillReportedOnce`: the fence rises during the run; the reply
  is `replaced` and `reports.count == 1`. Moving `gates.onReport` below the fence check fails it.
- S10 `aHoldCarriesItsReads` (`BringForwardReadsTests`): a hold=true run carries non-zero per-source reads.
  Writing it found a real bug: `handOff` cleared the flight before the hold path copied `flight?.reads`, so
  every hold report carried zero reads (the copy was dead code, which is why the mutant survived). `handOff`
  now returns the reads it held under the same lock. Red on the old code, green after.
- S19 `theDefaultProbeIsUnchanged`: `[.plain, .plain]` is invalid. Dropping the duplicate check fails it.
- Mutant proof: all three mutants applied to a scratch copy of `app/` outside the worktree (no `.build`);
  each new test failed there, and the copy was deleted.

## 9. Live re-check (the human, FixtureApp only, Stage Manager on)

Build first: `cd app && swift build`, then `make fixture`, quit FixtureApp and `open app/.build/FixtureApp.app` from this worktree.

1. **D5, tool on a queue.** Park FixtureApp in the strip, click TextEdit to bring it to the front, then run
   `app/.build/debug/hc-bring-check --live --runs 3 --trace --queue` from Cursor's terminal.
   - Record each `reads run=…` line, and the `thread=queue` on it.
   - Expected: outcome ok, with `target` yes > 0.
2. **D5, the real client.** Same setup, then run `uv run hc run --live --app FixtureApp "<task>"` 5 times
   (F053 B1), the task as in F053 § B1.
   - After each run, copy the last `"event":"bring_forward"` line from
     `~/Library/Logs/handcuffs/client-events.jsonl`, plus the `bring_forward` span from
     `~/Library/Logs/handcuffs/timing-<date>.jsonl`.
   - Expected: outcome ok, and FixtureApp in front during the step.
3. **If step 2 fails.** The terminal shows "macOS didn't bring FixtureApp forward; click FixtureApp once, then
   run again", never "(unknown)".
   - `return_us` null with `target_front_us` null means macOS dropped the request (cooperative activation).
     Then run `hc-bring-check --live --probe` in the same setup, record which rungs land, and take the C1/C2
     decision (ADR 0024 amendment).
   - `target_unknown` / `wide_unknown` making up nearly all of `polls` means the client can't read the front
     (H3). That calls for a read fix, not an activation fix.
4. **B5 again.** While the hold is on, switch to Finder. Record whether the reason is `user_moved` or
   `unknown_front`, and the `home_*` and `wide_*` counts on that run's line.
