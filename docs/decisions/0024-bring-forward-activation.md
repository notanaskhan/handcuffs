# 0024 — Bring-forward activation and the frontmost-app fact

**Status:** proposed (F052, 2026-12-17). Accepted when F052 passes; the activation ladder is confirmed or
amended by the activation probe in human batch A (docs/sprints/F052.md, "Manual check, part A").

**Context.** ADR 0001 decides *that* an unreachable app may be brought forward briefly. F052 builds the
client side and has to pick *how*: which activation call, how to know which app is frontmost, and when not
to do it at all. Since macOS 14, activation is cooperative: `activate(options:)`'s
`activateIgnoringOtherApps` "is deprecated in macOS 14 and will have no effect" (NSRunningApplication.h,
SDK 27.3), and `activate(from:options:)` "doesn't guarantee app activation; for cooperative activation, the
other application should call `yieldActivation(to:)` … prior". The client (`hc-client`) is not an
`NSApplication` and is never the active app, so it can't yield. The spike measured the round trip with
`open -b` (LaunchServices), not with `NSRunningApplication`, so the chosen call is unmeasured.

**Decision.**
1. **Activation ladder, nothing else** (`HCReach/RealActivator.swift`, the only file that may activate):
   1. `target.activate(from: home, options: [])` (macOS 14+): asks to take active status from the app the
      user is in;
   2. if that returns `false`: `target.activate(options: [])` once.
   - Options are always `[]`: only the main and key windows come forward, never `activateAllWindows`.
   - Restoring home uses the same ladder with the roles swapped (`home.activate(from: target, …)`).
   - **Not used:** `activateIgnoringOtherApps` (no effect since 14), `NSApp.activate`/`yieldActivation`
     (we are not an NSApplication), LaunchServices (`NSWorkspace.openApplication`, `open -b`: can launch an
     app that just quit), AppleScript (per-app Automation prompt, spike finding 13), `kAXFrontmostAttribute`
     / `kAXRaiseAction` writes, `unhide()`, un-minimizing, and any private window-server call.
   - If the batch A probe (`hc-bring-check --live --probe`, each rung forced on its own) shows neither rung activates from `hc-client`, F052 stays open and this ADR is
     amended with measured evidence before any other mechanism is used (human decision; LaunchServices
     would need a launch-race guard).
2. **Frontmost fact from Accessibility, not NSWorkspace.** `hc-client` parks its main thread in
   `dispatchMain()` and never turns a main run loop. NSRunningApplication's docs say time-varying properties
   "persist until the next turn of the main run loop", and `NSWorkspace.frontmostApplication` is KVO-updated
   the same way, so both can be stale here. The frontmost app is read fresh each time with
   `AXUIElementCreateSystemWide()` → `kAXFocusedApplicationAttribute` → `AXUIElementGetPid`. **No timeout is
   ever set on the system-wide element** (AXUIElement.h: that sets the timeout "globally for this process").
   The read runs on its own queue and is abandoned after 50 ms; while one read is outstanding, new reads
   return unknown at once. Unknown never counts as home or as the user's choice. Batch A's probe compares it
   with `NSWorkspace.frontmostApplication` and the owner of the frontmost layer-0 CGWindow (see Evidence).
3. **Scope.** Only reach code `off_stage` is brought forward. `off_space`, `fullscreen`, `minimized`,
   `not_running`, hidden apps and apps that aren't `.regular` activation policy are refused as
   `unreachable` with no activation: ADR 0001 point 5 says tell the user. `ok` is a no-op.
4. **Never fight the user.** Home is restored only if the frontmost app is still the target (or unknown
   after we activated). If the user moved to a third live `.regular` app, we stop and report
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

**Evidence.** Pending: the batch A activation probe (rung results, `became_front`, frontmost-source
agreement).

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
