# 0070 — Reach any app's window: unhide, un-minimize, reopen, switch Space, fix in place

**Status:** accepted (human direction 2026-12-22, product mode, extreme autonomy: "this should not be an issue, it
should be able to even if the window is not in the front"). Merged without deep review (human 2026-12-22); one
security-reviewer pass. Extends ADR 0001 § 5 (which told the user instead of acting), ADR 0024 (the activation
ladder) and ADR 0037 (F053 bring-forward and its hold). Autonomy policy: ADR 0067 (no new ask class).

## Context

Live 2026-12-22: "open Google Chrome and … open Granola" → "Opening Granola" → "I couldn't see Granola's window.
Bring it on screen and try again." Read-only probe of the human's Mac (`hc-reach-check com.granola.app`): Granola
(Electron) running, Stage Manager on, its window a strip thumbnail (`off_stage`). After a launch the app is already
the frontmost app, so the F053 engine refused (`targetIsFrontmost` → `unreachable`, exit 4). Any other code
(`off_space`: another Space or no window at all; `minimized`; `fullscreen`) was never brought forward, and a hidden
app was refused.

## Decision

1. **The brain brings forward every running-but-not-showing code** (`hc.session.bring_forward.REACHABLE`:
   off_stage, off_space, minimized, fullscreen; never not_running), still one gated, disclosed `bring_forward` per
   app per task (F053's `tried_apps`), through the same Gate (FocusChangeStage, the ask-first toggle), ticket,
   disclosure, hold and turn-end `bring_back`. The post-card re-check goes on while the app is still not showing
   (any of those codes). A step-level `unreachable` (the app moved between steps) still ends the run: that move was
   the user's (F053 "never fights the user").
2. **The client decides the window steps from its own fresh reach check** (`WindowRepairPlan`, pure): hidden →
   unhide; `minimized` → set `AXMinimized = false` on one minimized window; no window at all (no AX window and no
   layer-0 window of its own in the window server, on any Space) → reopen. A count it couldn't read never reopens,
   and an app with window-server windows (a Stage Manager strip app) is never asked to reopen (AppKit would make an
   untitled document). Then the existing ladder activates it (the AX `AXFrontmost` rung switches Space / stage) and
   the wait polls `Reach.reachableNow`, up to `repairMaxWait` = 2000 ms for those codes (300 / 800 ms for
   off_stage, unchanged). The brain's `wait_ms` is now 2000 (the schema's max) and its result wait 4.0 s.
   The stop latch, the task's cancel and an abort are read before each window step and again before the
   activation: a stop sends nothing more and activates nothing (security review MEDIUM).
3. **Fix in place.** When the target is already the frontmost app (a fresh launch, a window not made yet, an app
   arriving on stage), the engine runs the window steps and waits for reach without activating anything and
   without a hold (there is no home to restore). The wire answer is `ok` (or `timeout`: the target was in front).
4. **Honest ending.** A bring-forward for `off_space` that times out ends with "{app} didn't open a window" (exit
   17, app channel 1.9 `result.reason = no_window`: "Granola didn't open a window."). The generic `unreachable`
   sentence is now "I couldn't bring up {app}'s window." (we did try).
5. **Several launches in one turn.** After an allowed launch the turn's next line is read: another `launch` runs
   too (the task follows the last one, F193); anything else is counted as not run, as before (F192 D9).
6. **Electron.** Unchanged: F065's `AXManualAccessibility` probe runs after every walk that reaches `ok`, so once the
   window is up its tree is made readable (Granola is classed `opaque` if it never grows).

## Where it lives (one file per new API, once each; BringForwardScan + FlagScan + ActGuardrail pins)

- `HCReach/RealUnhide.swift`: `NSRunningApplication.unhide()`, only while the pid is still the bundle id.
- `HCReach/RealAXUnminimize.swift`: `AXUIElementSetAttributeValue(window, kAXMinimizedAttribute, false)` on the first
  minimized window (≤ 8 looked at, 50 ms per-element messaging timeout).
- `HCReach/RealReopen.swift`: `NSWorkspace.openApplication(at:configuration:)` (`activates`, no recents, no new
  instance) of the launch path's trusted URL (`LaunchTrust.trustedURL`, injected), only when the running process's
  bundle URL is that very copy.
- `HCReach/RealWindowRepair.swift`: the composite, built only by `HCClient/BringForwardWiring.swift`.
- The engine (`BringForward`, `BringForwardInPlace`) takes the backend as `windows:`; nil keeps F052/F053 exactly
  (the manual tool `hc-bring-check` builds it without one). Every step is logged as closed names
  (`repairs`, `in_place`) in client-events.jsonl.

## Apple docs checked (2026-12-22; SDK 27.3 headers and developer.apple.com)

- `kAXMinimizedAttribute` (AXAttributeConstants.h, writable):
  https://developer.apple.com/documentation/applicationservices/kaxminimizedattribute
- `AXUIElementSetAttributeValue`:
  https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
- `NSRunningApplication.unhide()` / `hide()` ("YES if the request … was successfully sent"):
  https://developer.apple.com/documentation/appkit/nsrunningapplication/unhide()
- `NSWorkspace.openApplication(at:configuration:completionHandler:)` (a running app is not started again; Launch
  Services sends it the reopen event) and `NSWorkspace.OpenConfiguration`:
  https://developer.apple.com/documentation/appkit/nsworkspace/openapplication(at:configuration:completionhandler:)
  https://developer.apple.com/documentation/appkit/nsworkspace/openconfiguration
- Reopen behaviour, `applicationShouldHandleReopen(_:hasVisibleWindows:)` (AppKit restores a minimized window or
  opens an untitled one when none is visible; Electron's `activate` event usually makes a window when none is open):
  https://developer.apple.com/documentation/appkit/nsapplicationdelegate/applicationshouldhandlereopen(_:hasvisiblewindows:)

## Consequences

- An unhidden, un-minimized or reopened window is not put back when home is restored (only the frontmost app is);
  the step is disclosed and logged. A document app with no window may get a new untitled window from the reopen.
- `off_space` covers "windows on another Space" and "no window"; the brain can't tell them apart on the wire, so a
  timeout there says "didn't open a window" (honest for the common case, a launch with no window).
- Still not handled: several instances of one app (no verified pid: the neutral off_space line), a step-level move
  by the user (ends the run), and a frontmost app whose windows are only on another Space (fixed in place, nothing
  to repair: it times out).

## Amendment (front-ok, live 2026-12-22)

Live: "open YouTube in a new tab in Chrome" from Cursor → launch verified → retarget → `bring_forward` answered
`refused_no_home` → "I couldn't bring up Google Chrome's window." The engine still required a restorable home. Now,
with the window backend, a home that can't be restored never refuses:
- the target already frontmost (per-app read or system-wide read) → in place, nothing activated, `ok` once reachable
  (already reachable when its window is on stage: nothing is done at all);
- the frontmost read failing twice (mid launch, a Stage Manager swap) → in place, nothing activated (only an
  un-minimize may run: unhide and reopen activate, so they are dropped; security pass MEDIUM);
- a non-user app (a panel, a menu-bar app) or our own app in front → the target is activated from it (the ladder),
  with no hold: there is nothing to put back. Never while Secure Event Input is on (a password panel in front: its
  keys could land in the target; security pass MEDIUM). This relaxes ADR 0024's "never activate without a home to restore" for
  that case only; a regular user app in front is still recorded as home and restored at the turn's end.
- The in-place wait counts "the user moved on" only after the target was seen in front.
The brain never asks when the observation says `ok` (the target in front with its window on stage). `bring_back`
answers `none` when the client holds nothing (no line); the brain's re-bring after a card treats an in-place `ok`
as back. Without the window backend (the manual tool) F052/F053 are unchanged (`noHome`, `targetIsFrontmost`).
