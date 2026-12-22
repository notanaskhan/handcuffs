# 0024 — Bring-forward activation and the frontmost-app fact

**Status:** proposed (F052, 2026-12-17). Accepted when F052 passes. The batch A activation probe ran on
2026-12-17 and amended the ladder order (Decision 1, Evidence).

**Context.** ADR 0001 decides *that* an unreachable app may be brought forward briefly. F052 builds the
client side and has to pick *how*: which activation call, how to know which app is frontmost, and when not
to do it at all. Since macOS 14, activation is cooperative: `activate(options:)`'s
`activateIgnoringOtherApps` "is deprecated in macOS 14 and will have no effect" (NSRunningApplication.h,
SDK 27.3), and `activate(from:options:)` "doesn't guarantee app activation; for cooperative activation, the
other application should call `yieldActivation(to:)` … prior". The client (`hc-client`) is not an
`NSApplication` and is never the active app, so it can't yield. The spike measured the round trip with
`open -b` (LaunchServices), not with `NSRunningApplication`, so the chosen call is unmeasured.

**Decision.**
1. **Activation ladder, nothing else** (`HCReach/RealActivator.swift`, the only file that may activate).
   Amended by the batch A evidence:
   1. **primary:** `target.activate(options: [])`: the only rung that brought the target forward (3 of 3);
   2. **fallback**, only if that returns `false`: `target.activate(from: home, options: [])` (macOS 14+).
   - **Why keep the fallback.** On macOS 27.2 it returned `false` and activated nothing in all 3 attempts,
     so today it is a no-op that costs one call only when the primary already failed. It is the documented
     cooperative path, so it is the one most likely to work if a later macOS refuses un-yielded plain
     requests; dropping it would turn that change into a silent `failed` instead of a measured fallback.
     It can never do more than the primary (same options, same target), so it adds no new behaviour.
     `hc-bring-check --probe` keeps forcing each rung separately, so the evidence can be re-taken on any
     macOS update.
   - Options are always `[]`: only the main and key windows come forward, never `activateAllWindows`.
   - Restoring home uses the same ladder with the roles swapped (`home.activate(options: [])`, then
     `home.activate(from: target, …)`).
   - **Not used:** `activateIgnoringOtherApps` (no effect since 14), `NSApp.activate`/`yieldActivation`
     (we are not an NSApplication), LaunchServices (`NSWorkspace.openApplication`, `open -b`: can launch an
     app that just quit), AppleScript (per-app Automation prompt, spike finding 13), `kAXFrontmostAttribute`
     / `kAXRaiseAction` writes, `unhide()`, un-minimizing, and any private window-server call.
   - If the batch A probe (`hc-bring-check --live --probe`, each rung forced on its own) shows neither rung activates from `hc-client`, F052 stays open and this ADR is
     amended with measured evidence before any other mechanism is used (human decision; LaunchServices
     would need a launch-race guard).
2. **Frontmost fact from Accessibility only, not NSWorkspace or the window list** (confirmed by batch A). `hc-client` parks its main thread in
   `dispatchMain()` and never turns a main run loop. NSRunningApplication's docs say time-varying properties
   "persist until the next turn of the main run loop", and `NSWorkspace.frontmostApplication` is KVO-updated
   the same way, so both can be stale here. The frontmost app is read fresh each time with
   `AXUIElementCreateSystemWide()` → `kAXFocusedApplicationAttribute` → `AXUIElementGetPid`. **No timeout is
   ever set on the system-wide element** (AXUIElement.h: that sets the timeout "globally for this process").
   The read runs on its own queue and is abandoned after 50 ms; while one read is outstanding, new reads
   return unknown at once. Unknown never counts as home or as the user's choice. Batch A's probe compares it
   with `NSWorkspace.frontmostApplication` and the owner of the frontmost layer-0 CGWindow (see Evidence).
   The engine and the service read **only** the AX source: `ActivationBackend.frontmost()`, which
   `RealActivator.frontmost()` forwards to the AX reader (`reader.ax()`). The other two sources are read only
   inside `RealFrontmost.report()`: `frontmostApplication` may appear nowhere else in app/Sources, and
   `.report()` is called only by the probe (`ActivationProbe.swift`) and by `RealActivator`'s forwarding
   `report()`. Static pins: `BringForwardScan` and `BringForwardGuardrailTests`
   (`theActivatorForwardsTheAXReaderAndOnlyReportReadsNSWorkspace`).
3. **Scope.** Only reach code `off_stage` is brought forward. `off_space`, `fullscreen`, `minimized`,
   `not_running`, hidden apps and apps that aren't `.regular` activation policy are refused as
   `unreachable` with no activation: ADR 0001 point 5 says tell the user. `ok` is a no-op.
2b. **Per-app frontmost first (amended 2026-12-17, live Stage Manager run, contract Rev 7).** The system-wide
   read came back unknown for a whole run during a strip-to-stage transition (an abandoned read blocks the
   reader). The engine now reads `AXFrontmost` on the target's and home's application elements first, each
   with its own 50 ms element timeout (`RealAppFront`), and uses the system-wide read only when neither says
   "me" (it is the only way to name a third app). Both sources are AX; NSWorkspace stays out.
   https://developer.apple.com/documentation/applicationservices/kaxfrontmostattribute
2c. **Stage Manager arrival.** With Stage Manager on or unknown and the target frontmost, the wait may run to
   800 ms (never past `wait_ms`), because the strip-to-stage animation outlasted 300 ms live.
4. **Never fight the user, never strand them.** After an accepted activation (amended, Rev 7) home is
   restored unless a third live `.regular` app is positively in front; unknown or non-regular fronts don't
   stop the restore. Only a denied activation with the target never seen leaves the front alone. If the user moved to a third live `.regular` app, we stop and report
   `focus_changed`; if the target pops up again within the 100 ms settle, the user's choice (never home) is
   re-activated once.
5. **Never change system settings.** No preference writes, no `defaults`, no subprocesses, enforced by a
   static guard over HCReach and the bring-forward files (F052 test step 4).

**Consequences.**
- The bring-forward may be denied by the system on some macOS versions; that is reported as `failed`, never
  worked around silently.
- With Stage Manager on, an app whose windows sit on *another* Space may still be classified `off_stage`
  (Reach has no public Space API). Activating it can switch Spaces if the user's "switch to a Space with
  open windows" setting is on; restoring home switches back. Disclosed by F053; recorded in batch B.

**Evidence (batch A, 2026-12-17; record: `docs/batches/batch-a-record.md`, item 12).** macOS 27.2,
Stage Manager off, FixtureApp built from main, home = Cursor, `hc-bring-check --live --probe` from the
terminal (a plain process with no NSApplication and no main run loop, like `hc-client`):
| Rung (forced alone) | returned | came to the front | front after | home restored | return |
|---|---|---|---|---|---|
| `activate(from:options:)` ×3 | false ×3 | never | — | yes ×3 (nothing to restore) | — |
| `activate(options:)` ×3 | true ×3 | yes ×3 | 53 / 21 / 96 ms | yes ×3, no late landing | 51 / 41 / 44 ms |
- Verdict: **plain works**. No escalation.
- Frontmost sources: the AX focused app saw the target every time; `NSWorkspace.frontmostApplication` stayed
  on home every time (stale without a main run loop, as predicted); the frontmost layer-0 window owner showed
  the target once. So AX is the only reliable source here.
- Round trip (front + return): 104 / 62 / 140 ms, inside spec § 7 (p50 ≤ 250 ms). This measures activation
  only; the engine's reach-based timings are measured by the `--live --runs` check (Manual check A5–A8).
- Not covered: Stage Manager on (`off_stage`, the case the engine actually brings forward) and the
  other-Space limit below. Those stay in the A5–A8 / batch B steps.

**Evidence (live Stage Manager run, 2026-12-17, at 2828bbf).** Stage Manager on, FixtureApp in the strip, home =
Cursor, `hc-bring-check --live --runs 5 --trace` (trace: `f052-trace-1.log` in the session scratchpad, 36 lines):
| Run | outcome | target front | reach | return | total | restore | front after |
|---|---|---|---|---|---|---|---|
| 1 | ok | 241 ms | 338 ms | 40 ms | 383 ms | restored | home |
| 2 | ok | 7 ms | 199 ms | 43 ms | 246 ms | restored | home |
| 3 | ok | 7 ms | 201 ms | 33 ms | 242 ms | restored | home |
| 4 | ok | 93 ms | 198 ms | 27 ms | 235 ms | restored | home |
| 5 | ok | 7 ms | 202 ms | 29 ms | 238 ms | restored | home |
- `stage_extended=true` on every run. The first failing run (c7f96a2) is explained: there the activation itself
  took about 240 ms to land, so a 300 ms wait couldn't also cover the 180–190 ms strip-to-stage animation.
- **Arrival.** `on_stage` turns true when the growing CG window reaches about 75–80 % of the AX frame
  (682×576 or 706×593 against 900×732), 180–190 ms after the target is in front. Thumbnail sizes during the
  animation: 138×158, 200×214, 276×276, 318×307, 360×338 (x ≈ −137…−10); the resting strip thumbnail was
  95×115 in batch A and 138×158 here.
- **`AXFrontmost` is the app's own view, and it leads.** The per-app read of FixtureApp said 1 from the first
  poll of every run, including polls where the engine's view was home (run 4, 5.6 ms) or unknown (run 1,
  6.4 ms). Two reasons, both expected: (a) the trace's columns are read *after* the engine's read for that poll
  (the trace runs after `reachableNow`, and its own reads take time), so they're later than `t_ms`; (b) the
  application answers `AXFrontmost` itself, and it turns true once the app has taken the activation, before the
  window server finishes bringing its window on stage. So it is good evidence that our activation landed (it
  starts the 800 ms extension and marks the target as seen), and never evidence of reach: only `onStage` makes
  the target reachable (test `theAppsOwnFrontmostAloneNeverMakesItReachable`).
- **System-wide read.** It was `-` (unknown) at the first poll of runs 1 and 4 and in run 1 until 241 ms, then
  agreed with the per-app reads. That matches the abandoned-read diagnosis (2b): the per-app source carried the
  run.
- **Cap: 800 ms stays.** The worst observed reach was 338 ms after the activate call (a 241 ms activation plus
  the animation). The extension costs time only when the target never comes on stage (the run returns as soon
  as `onStage` holds), and slower Macs, larger windows and display settings can stretch the animation, so the
  headroom is kept rather than cut to 600 ms. It can be lowered later with more data (`stageMaxWait`,
  ≤ 1000 ms by `BringForwardLimits.valid`).
- Poll gaps in the trace (20–90 ms, 235 ms once in run 1) are mostly the trace's own extra AX reads plus AX
  calls to FixtureApp timing out at 50 ms while it's busy being activated; untraced runs poll every 5 ms plus
  the reads.

**Docs, checked 2026-12-17** (doc JSON at `developer.apple.com/tutorials/data/documentation/...`, plus the
SDK 27.3 headers NSRunningApplication.h, NSApplication.h and AXUIElement.h):
- https://developer.apple.com/documentation/appkit/nsrunningapplication/activate(from:options:) (macOS 14.0+)
- https://developer.apple.com/documentation/appkit/nsrunningapplication/activate(options:) (macOS 10.6+)
- https://developer.apple.com/documentation/appkit/nsapplication/activationoptions/activateignoringotherapps (deprecated 14.0)
- https://developer.apple.com/documentation/appkit/nsapplication/activationoptions/activateallwindows
- https://developer.apple.com/documentation/appkit/nsapplication/yieldactivation(to:) (macOS 14.0+)
- https://developer.apple.com/documentation/appkit/nsapplication/activate() (macOS 14.0+)
- https://developer.apple.com/documentation/appkit/nsrunningapplication (run-loop note on time-varying properties)
- https://developer.apple.com/documentation/appkit/nsworkspace/frontmostapplication
- https://developer.apple.com/documentation/appkit/nsrunningapplication/ishidden
- https://developer.apple.com/documentation/appkit/nsapplication/activationpolicy-swift.enum
- https://developer.apple.com/documentation/applicationservices/1462095-axuielementcreatesystemwide
- https://developer.apple.com/documentation/applicationservices/kaxfocusedapplicationattribute
- https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout

## Amendment 2026-12-18 (F053, ADR 0037): decision 4 under the human's R1 decision
Human decision (2026-12-18, recorded in F053's features.json notes): the target is held in front until the turn
ends. The engine gains a bring step that writes one hold record (`hold: true`) and a separate, bounded restore
step (hard cap 650 ms; one activation; no settle re-activation). Home is activated at release only if both
per-app reads and the system-wide read show the target in front, home is the same live instance, Secure Event
Input is off and no switch away or user takeover was seen during the hold; otherwise everything is left alone
with a closed reason. Every other outcome of the bring step restores at once, as before. `hc-bring-check` keeps
the original combined path (`hold: false`).

## Amendment 2026-12-18 (fix-f053-activation, batch B; contract addendum docs/sprints/F053-activation.md)
- **Finding.** On macOS 27.2 an accepted `activate(options: [])` (YES means the request was *sent*, per the SDK 27.3
  header) can be dropped by cooperative activation: hc-client isn't the active app and the active app didn't
  yield. Batch B: FixtureApp never came forward with TextEdit in front. The engine reported `failed` safely.
- **Wire rule change (amends F052 Rev 2 item 7).** `bring_forward_done.return_us` is non-null only if the target
  was seen in front, or a restore activation ran (`restored` or `failed`). An accepted request that macOS never
  acted on reports `return_us: null`, so it is no focus change and isn't counted. Pinned by
  `BringForwardServiceTests.outcomesMapToTheWireDeterministically`.
- **Probe-only rungs.** `hc-bring-check --live --probe` also forces `ax_frontmost` (an AX `kAXFrontmostAttribute`
  write) and `workspace_open` (`NSWorkspace.openApplication`, running app only). Both are measurement only:
  - `ActivationRung` (the engine's ladder) has no case for them;
  - their API calls live in `hc-bring-check/ProbeOnlyRungs.swift` alone (BringForwardScan);
  - decision 1's ban stays for the engine. Adopting either needs this ADR amended again and a human decision,
    after the D1–D4 probe results.

## Amendment 2026-12-22: Accessibility rung first (human decision)

**Decision (the human, in their own session, 2026-12-22):** asked "use the Accessibility permission you already
granted to tell macOS 'make this app frontmost' … the downside: the agent can pull any app to the front mid-task,
even while you're typing somewhere else. Double-Esc still stops it. Approve it?", the human answered "yes".

**Why:** live on macOS 27.2.1 the ladder's `activate(options:)` and `activate(from:options:)` were refused for the
agent's background process (`bring_forward` failed after 2.2 s; "open Chrome, new tab, open YouTube" stopped after
the new tab). An Accessibility client may set the app's `AXFrontmost`.

**Change:** `ActivationRung.axFrontmost` is the ladder's first rung. `HCReach/RealAXRaise.swift` (the only file that
may name `kAXFrontmostAttribute` for writing, `AXUIElementSetAttributeValue`, `AXUIElementPerformAction` and
`kAXRaiseAction`, once each; pinned by BringForwardScan) sets `AXFrontmost = true` on the target app's element
(50 ms element timeout) and raises its main window. The engine still verifies by re-reading the frontmost app; the
plain and from-source rungs follow when the app refuses. `bring_forward` stays a gated focus-change action. The
probe tool's probe-only `ax_frontmost` measurement is unchanged. Merged without deep review (human 2026-12-22, ship
fast); one security-reviewer pass.
