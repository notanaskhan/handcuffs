# 0049 — The character cursor lives in hc-client: an accessory app with one click-through, non-activating panel per agent

**Status:** proposed (F069 contract Rev 2.1, approved 2026-12-18). Accepted when F069 passes.

## Context
- The brief says the character is the cursor: the agent's avatar moves on screen to where it is about to act.
- The `overlay` message (brain to client: cursor, notice, colour, avatar) and the `overlay` hello capability
  already exist. F053 sends a bring-forward notice when the client announces `overlay`. Until now no client
  announced it.
- Before F069, hc-client had no AppKit. Its main thread was parked in `dispatchMain()`.

## Decisions
1. **Where it runs: hc-client.**
   - `overlay` already goes from the brain to the client.
   - It works for `hc run` from a terminal and for menu-bar app trees alike.
   - The client's pid is already "ours" everywhere: capture refuses own windows, act row 9 refuses our own
     app, bring-forward has `.ownApp`, and the brain hard-denies the `dev.handcuffs` prefix.
   - Rejected: the menu-bar app (CLI runs have none, and G-A1 keeps it away from HCClient) and a third helper
     process (another pid to exclude, more latency).
2. **Module `HCOverlay`, which depends on HCProtocol only.**
   - `OverlayModel` and `OverlayGeometry` hold the logic and use no AppKit.
   - `OverlayPanel`, `AgentCursorView` and `PanelRenderer` are the AppKit renderers.
   - `OverlayHost` owns the main thread. `AppShell` is the seam the tests record through.
3. **The main thread.**
   - `HCBridge.HCClient.main(handlers:park:)` runs `handlers` on main, then creates the bridge task, then
     parks the main thread.
   - `OverlayHost.prepare` runs inside `handlers`, before the bridge task exists. It:
     1. checks for a window-server session;
     2. creates `NSApplication.shared`;
     3. sets `setActivationPolicy(.accessory)` (a refusal means not started);
     4. installs the quit delegate;
     5. begins the App Nap activity;
     6. sets `started`.
   - The hello's capabilities then list `overlay` only when it will draw.
   - `park` runs `NSApp.run()` when started, else `dispatchMain()` as before.
   - Unbundled executables default to `.prohibited`, which "may not create windows", so `.accessory` is set
     explicitly. `.regular` is never used.
4. **The off switch.**
   - Only the exact value `HC_OVERLAY=off` turns the overlay off, the same rule as `HC_STOP_TAP`. The overlay
     is the disclosure side, so a near-miss keeps it on. No window-server session also means off.
   - Every test that spawns the real client sets the switch (guardrail G-O4).
   - The brain never keeps or names it, so a real run always has its cursor.
5. **The panel.** All of it is set in `init` and nothing changes it later (G-O1, G-O2):
   - style mask exactly `[.nonactivatingPanel]` (borderless);
   - `canBecomeKey` and `canBecomeMain` false;
   - `ignoresMouseEvents`;
   - `hidesOnDeactivate` false (the NSPanel default is true, and our app is never active);
   - `isFloatingPanel` first, then `level = .statusBar` (setting floating resets the level);
   - collection behaviour `[.canJoinAllSpaces, .transient, .ignoresCycle, .fullScreenAuxiliary]`;
   - clear, with no shadow, out of the Windows menu, no animation;
   - `setAccessibilityElement(false)` on the panel and on the view.
   - It is shown only with `orderFrontRegardless()`, and only in `PanelRenderer`.
6. **Hide first, on every stop path, without waiting for the brain.** There are three layers:
   - a `StopLatch.onTrigger` observer, run by the caller that set the latch, outside the lock (this covers
     the tap thread's double Esc);
   - a `SessionGuard.attach(first:)` hook, run synchronously at the top of `stop`, `latched` and `disarmed`,
     before any guard-queue work;
   - idempotent `afterRelease` and `afterDisarm` hooks. These lists now append instead of replacing (before
     this change a second `attach` silently overwrote the first).
   - Each layer only calls `hideAll()`: a lock, a latch on the model, and `main.async`.
   - Security review L1: pending commands are compacted on every enqueue (at most one create and one
     place/hide per agent), and a stop replaces them with a single `hideAll`, so a stalled main thread never
     grows memory.
   - After a stop nothing is shown again in that process, consistent with one Live period per process.
   - `LiveArming` is not touched (G8).
7. **The quit Apple Event.**
   - `applicationShouldTerminate` sends the quit through the guard: `leave(ClientExit.quitEvent,
     reason: .quitEvent)`, run off main. `.quitEvent` logs its own line (`hc-client: stopped: asked to
     quit`) and is told to the brain as a `signal` stop.
   - Security review L2: when the event's `kAEQuitReason` ('why?') is a session end (`kAEShutDown`,
     `kAERestart`, `kAEReallyLogOut`, `kAEQuitAll`), the reply is `.terminateLater`, so a logout is never
     interrupted. The guard's exit ends the process moments later, and `reply(toApplicationShouldTerminate:)`
     is never needed. Any other quit gets `.terminateCancel`. AERegistry.h:602 lists the reasons;
     `terminateLater` "causes Cocoa to run the run loop in the NSModalPanelRunLoopMode until your app
     subsequently calls reply(toApplicationShouldTerminate:)".
     https://developer.apple.com/documentation/appkit/nsapplication/terminatereply/terminatelater
   - The `.signal` reason means the brain hears `stop{signal}` before the session closes, so `hc run` and an
     app tree both report a stop.
   - Nothing calls `terminate` (G-O6).
8. **App Nap.** The host holds `beginActivity([.userInitiatedAllowingIdleSystemSleep, .latencyCritical])` for
   the life of the process. Plain `.userInitiated` includes `.idleSystemSleepDisabled`, which would keep the
   Mac awake.
9. **The brain.**
   - Per agent, one `OverlayState` keeps the cursor and the notice together. A move keeps F053's notice, and
     a notice keeps the cursor.
   - `Session._deliver` is the choke point every action path reaches. It attaches the point to
     `Dispatched.cursor` (`field(repr=False)`):
     1. the centre of the target row's frame;
     2. else, for an act at focus, the focused row's;
     3. else nothing.
   - `ActSender.deliver` awaits one overlay before it registers the result. With no point of its own the
     cursor goes to the agent's last point; with no point at all nothing is sent.
   - The F034 rule holds: nothing is awaited between the last stop check and the write.
   - A stopped run moves no cursor. A failed overlay is logged by type name only and never changes the act.
   - Security review L4: the move is capped at 50 ms (`MOVE_LIMIT_S`), so a slow overlay write can't eat into
     the act's 2 s ticket.
   - The turn's start and end each send a hide, bounded to 100 ms and shielded.
   - In Rehearsal no act is written, so the cursor never moves; the two hides still go out when the client
     announced `overlay`. That is harmless (the panel is created hidden and stays hidden) and keeps one code
     path for both modes (test_turn_overlay.py).
   - `park` runs the AppKit loop exactly when the host started (`parkChoice(started:)`), the same flag the
     hello reads, so `overlay` is never announced without the AppKit loop running.
10. **Never observed as a target.**
    - An observe whose reach resolves to our own pid or bundle walks nothing, sends nothing and prints its own
      fixed line: `handcuffs client: observe refused (handcuffs's own app)`.
    - The panel's level is not 0, so `RealFrontmost`'s first layer-0 entry and `CapturePolicy`'s
      `layer == 0` never pick it.
    - `SCContentFilter(desktopIndependentWindow:)` never composites it.
    - The menu-bar task list keeps only `.regular` apps, and hc-client is `.accessory`.
    - Nothing resolves an app by name (G-O9).
11. **At most 8 panels**, one per agent id. A ninth agent is ignored and logged once. `agt_session` only
    clears. A panel is created hidden on the agent's first overlay, which is the turn-start hide.

## Exit codes (client → brain)
| Client exit | Meaning | Brain |
|---|---|---|
| 0 | normal end (brain EOF, the app's stop line gone) | its own outcome |
| 1 | the bridge could not open | 5, "the client helper stopped before it connected" (`EXIT_NO_CLIENT`) |
| 2 | no session token / an unusable app stop line | 5 |
| 3 | not trusted for Accessibility | 3 and the grant message |
| 4 | a handler threw (stopped on error) | its own outcome |
| **6** | **a quit Apple Event (F069)** | **15 (`EXIT_STOPPED`), "hc: stopped (the client helper was asked to quit)."; never the brain's own exit 6 (`EXIT_NO_OBSERVATION`)** |

## "hc-client never turns a main run loop": what changes with the overlay on
| Assumption | With the loop | Covered by |
|---|---|---|
| `RealFrontmost`: `NSWorkspace.frontmostApplication` may be stale (probe comparison only) | fresher; the decision stays the AX focused app | comment updated; fakes; batch B B7 on/off |
| `LaunchTrust` avoids NSWorkspace's running list | unchanged: kernel paths | existing tests; comment updated |
| `RealWorkspace`: `NSRunningApplication` time-varying properties | may refresh between reads; steps re-read pid and launch date | fakes; B7 on/off |
| NSWorkspace notifications | none observed | G-O7 |
| `DispatchQueue.main` in HCClient, HCReach, HCAccess | none, so the act path never lands on the AppKit thread | G-O8 |
| `ExitSignals` (DispatchSource) | unchanged: not on main | existing tests; B5 |
| `exit()` from the guard queue while main runs AppKit | atexit handlers run beside a possible draw; the overlay holds nothing to flush | B5/B11 exit codes and no new crash reports |

## Cuts from the contract (recorded)
- `ClientWiring.stopHooks(guard:lease:bringForward:overlay:)` became `ClientWiring.overlay(_:latch:sessionGuard:)`:
  the lease release and the bring-forward abort stay where ClientApp already attaches them (two existing scans pin
  those lines). `ComposedStopTests` shows one stop runs the mic close, the hide, the lease release and the abort.
- `HCClient.main(handlers:park:)` became `HCClient.park(with:)` (a trailing argument re-indented all of ClientApp).
- First hooks take no `StopReason` (`disarmed()` has none).
- The quit e2e lives in `tests/e2e/test_link_client_quit.py` (it needs the e2e fake child).
- § 8a measured: the brain's cost of the cursor per act is one overlay message built and written. On
  2026-12-18, with the machine's load average about 16, the lower quartile over 400 interleaved acts was
  0.034 ms with the overlay off and 0.272 ms with it on, so about 0.24 ms per act. Under heavy load (around 60)
  the median difference reached 0.54-0.60 ms. The test asserts that the lower-quartile difference over
  interleaved on/off batches stays under 0.5 ms (`test_the_cursor_adds_well_under_half_a_millisecond_per_act`).
  B9 measures it live.

## Consequences
- `.statusBar` sits above `.floating` (the F180 task bar) and below `.popUpMenu`, so an open menu, including
  our own Stop menu, covers the cursor. That is acceptable: the cursor takes no clicks. F153 (ADR 0053): the confirmation pop-up sits one level above `.statusBar`, so the cursor never covers a trusted line, and clicks pass through the cursor to the card.
- `.transient` hides the cursor in Mission Control.
- Notices are not drawn yet (F070). The avatar artwork and the single identity source come with F111/F152.
- No new TCC service: the overlay draws our own window and captures nothing.
- **Residual:** `kill -9` of the client removes its windows with the process. A hung brain leaves the cursor
  where it was until peer loss is detected (heartbeats, about 1 s).

## Sources (checked 2026-12-18; SDK MacOSX27.3, Swift 6.4.4)
- `NSWindow.StyleMask.nonactivatingPanel`: "a panel … that does not activate the owning app" (NSWindow.h:51).
  https://developer.apple.com/documentation/appkit/nswindow/stylemask-swift.struct/nonactivatingpanel
- `ignoresMouseEvents`: "whether the window is transparent to mouse events".
  https://developer.apple.com/documentation/appkit/nswindow/ignoresmouseevents
- `canBecomeKey`: "Attempts to make the window the key window are abandoned if the value of this property is
  false". https://developer.apple.com/documentation/appkit/nswindow/canbecomekey
- `hidesOnDeactivate`: "the default value for NSPanel is true".
  https://developer.apple.com/documentation/appkit/nswindow/hidesondeactivate
- `NSWindow.CollectionBehavior` (`transient`: "floats in Spaces and hides in Mission Control"; `ignoresCycle`;
  `fullScreenAuxiliary`; `canJoinAllSpaces`).
  https://developer.apple.com/documentation/appkit/nswindow/collectionbehavior-swift.struct
- `NSWindow.Level`: "stacking by level takes precedence".
  https://developer.apple.com/documentation/appkit/nswindow/level-swift.struct
- `orderFrontRegardless()`: "without changing either the key window or the main window".
  https://developer.apple.com/documentation/appkit/nswindow/orderfrontregardless()
- `NSApplication.ActivationPolicy.accessory` and `.prohibited` ("the default for unbundled executables").
  https://developer.apple.com/documentation/appkit/nsapplication/activationpolicy-swift.enum/accessory
- `NSPanel.floatingPanel` (NSPanel.h:15).
- `ProcessInfo.beginActivity(options:reason:)`. NSProcessInfo.h:382-384: `NSActivityUserInitiated` includes
  `NSActivityIdleSystemSleepDisabled`; `NSActivityUserInitiatedAllowingIdleSystemSleep` masks it out.
  https://developer.apple.com/documentation/foundation/processinfo/beginactivity(options:reason:)
