# 0071 — Click ladder for taps, ending in a real-pointer click

**Status:** accepted (pointer-click, 2026-12-23; human direction "move cursor, click around", product mode).
Advances the plan's reserved "coordinate clicks" slot (plan.md lists it as ADR 0008, a number later used for
the element fingerprint) and F083's direction; it does not implement F083 (vision-located coordinates) or F130
(opt-in pointer lending): see "Relation" below.

**Context.** Live 02:35 steps log: "open YouTube in Chrome and search for lo-fi music" → `keys cmd+t`,
`put youtube.com`, `keys return` verified; then `tap` "YouTube" failed `unsupported` four times (re-planned each
time, then ended). Most web and Electron elements (clickable divs, images, tiles, custom components) have no
role AXPress serves, or no AXPress action, so F057's press answered `failed/unsupported` before doing anything.

Then live 03:12 (Music.app, "play a random music in music"): `tap` "Music" ×3 failed `unsupported` — a native
sidebar row's text, not a web element. So the fix is a general ladder for every element kind.

**Decision.**
- **Click ladder (HCClient.ClickLadder, run by ActPress for every tap target that passes F057's target checks on
  S0: not gone, same role and label, not secure, not a window control; enabled — or, for text, images, groups,
  rows and cells, no AXEnabled at all; never disabled).** Rungs in order; the next rung runs only when the one
  before did nothing (not offered, or the AX call answered `actionUnsupported`/`notImplemented`). A rung that may
  have acted ends the tap with its read-back; `no_effect` goes back to the brain to be re-planned and re-gated
  (security pass HIGH: a second rung after an action that may have landed could fire an async Send or Pay twice).
  1. `press`: AXPress on the target when it offers AXPress (any role except rows, cells and `neverRoles`).
  2. `ancestor_press`: the target offers no AXPress: AXPress on the nearest ancestor (≤ 3 levels, stopping at a
     row, cell or container) that offers it, only if enabled, not secure, not a window control, and unlabelled or
     labelled like the target (the control the gate judged, never a different one).
  3. `select`: the nearest `AXRow` (≤ 3 levels; else a target `AXCell`) whose `kAXSelectedAttribute` is settable:
     one `kAXSelected = true` write (`HCAccess/RealAXSelectBackend.swift`, the only such write, pinned), behind the
     effect gate; verified when it reads selected within 300 ms (already selected: verified, nothing written).
     Opening an item (AXPress on the row, or a double-click) is not done: the planner has no "open" form yet.
  4. `show_menu` / `pick`: a pop-up or menu button offering AXShowMenu but not AXPress; a menu item offering
     AXPick but not AXPress (`AXActName`, a closed switch in RealAXPressBackend's one perform call).
  5. `pointer`: the real-pointer click below.
  The rung that acted goes back in `act_result.via` (protocol v1.13, closed enum, never on `refused`) and into
  the brain's local steps log (`via`).
- **Client (HCClient.PointerClick, the ladder's last rung).** Same act, same ticket and gate decision. Never for
  containers/windows or value-by-position controls (`neverRoles`: AXWindow, AXWebArea, AXScrollArea, AXList,
  AXTable, AXOutline, AXGrid, AXToolbar, AXTabGroup, AXRadioGroup, AXSlider, AXScrollBar, AXSplitter, …). Nothing is posted
  (the tap stays `failed/unsupported`) unless: the app is frontmost; a click point exists (the AX frame clipped
  to its AX window and to the display holding most of it, at least 2 pt a side; NaN/huge/zero-size/off-screen
  refuse); the first on-screen window under the point (window server, front to back) is the app's own (our
  own character cursor — our pid, status-bar layer 25, ≤ 96 pt — is looked through; every other own window,
  e.g. a card or the task bar, blocks; no window refuses); and the AX hit-test of the app at that point is the
  target, or inside it (≤ 12 levels) through inert nodes only (AXStaticText/AXImage/AXGroup offering no
  AXPress), never an ancestor (security pass HIGH: a nested "Buy now" inside a benign group is never clicked).
  Then, right before the down: latch, Live and task fence;
  Secure Event Input (`secure_field`); the user's hands (no key or button down, no mouse move/drag/scroll in the
  last 300 ms; waits ≤ 600 ms, else `busy`: never fight the user); still frontmost (`wrong_app`); the aim, window
  stack and hit-test read again and the same point (else `stale`: a banner or reflow arrived); the effect gate
  (latch, Live, sleep gap, expiry). One left down, 12 ms, one up at the point, both through `HeldLedger` (recorded
  and journaled before posting, so a stop's `releaseAll` posts the up; an up that fails twice ends Live). The
  user's pointer is warped back to where it was, unless it is no longer at the click point (the user moved it).
  Re-observe at 0/40/150/400 ms: the target's read-back, the app's focus, or its window bounds changed →
  `verified`; else `unverifiable` (a click may act invisibly; never "nothing happened").
- **Posting route.** Keys and modifiers still go to one pid (`postToPid`). A mouse button goes to the HID event
  tap at its recorded point (`post(tap: .cghidEventTap)`), because the window server must route a click to the
  window under the point; a pid-addressed mouse event carries no window and is not hit-tested. The occlusion and
  hit-test checks above are what make the HID route safe. A spare up at a recorded point (stop release, crash
  replay) is harmless.
- **Gate.** No new bypass and no new class: the click is the same `tap` action the gate already judged (send,
  spend, grant, password-manager and every other ask class still ask; the label-based classification is
  role-agnostic). Every action path reaches it only through ActPress after the ladder.
- **Brain (hc.session.tap_fallback).** In armed Live, a tap whose target role the AX ladder may not serve
  (outside buttons, checkboxes, radios, links, disclosure triangles, rows, cells, pop-up/menu buttons, menu items
  and the editable roles; never secure, never `neverRoles`) first brings its app forward through `input_front` (the same gated rebring keys use: its
  own ticket and disclosure, its cap of 6 per task, never after the user moved away from a hold). A tap that
  comes back `failed/unsupported` with the app held in front marks its target (fingerprint) unclickable for the
  task; without a hold, the next tap on it is brought forward first, and a second `unsupported` marks it. An
  identical tap on an unclickable target is never dispatched again: the turn re-plans with the failure note plus
  one fixed note (`UNCLICKABLE_NOTE`: "That element can't be clicked here … Try another way: a keyboard shortcut,
  a different element, or searching instead."), no screen text. The skipped tap counts as a failed step, so
  F067's retry cap still pauses a loop.
- **Overlay.** F069 already sends the character cursor to the target row's frame centre, awaited, before every
  act; the click point is that centre unless clipping moved it. The overlay stays click-through (visual only).
- **Guardrails (pinned in tests).** The mouse/pointer CoreGraphics APIs live only in `HCInput/RealEventSink.swift`
  (one `post(tap: .cghidEventTap)` inside the button branch, keys still `postToPid`; one
  `CGEvent(source: nil)?.location`; one `CGWarpMouseCursorPosition`; `.cghidEventTap`, the warp and
  `CGDisplayMoveCursorToPoint` banned everywhere else). `AXUIElementCopyElementAtPosition` only in
  `HCAccess/RealAXHitTest.swift`, on the app element, never the system-wide element, read-only. `RealPointer` and
  `RealAXHitTest` built only in `ActWiring`. In `PointerClick` the one `ledger.down(.button(.left), …)` follows
  the effect gate with nothing in between; left button only; `PointerClick(` only from ActPress.

**Docs checked (2026-12-23, developer.apple.com):**
- `CGEvent.post(tap:)` (macOS 10.4+), `CGEventTapLocation.cghidEventTap`:
  https://developer.apple.com/documentation/coregraphics/cgevent/post(tap:)
- `CGEvent(mouseEventSource:mouseType:mouseCursorPosition:mouseButton:)` (10.4+; global coordinates; the button
  argument matters only for "other" buttons):
  https://developer.apple.com/documentation/coregraphics/cgevent/init(mouseeventsource:mousetype:mousecursorposition:mousebutton:)
- `CGWarpMouseCursorPosition` (10.0+; moves the pointer "without generating or posting any events"):
  https://developer.apple.com/documentation/coregraphics/cgwarpmousecursorposition(_:)
- `CGEvent.location`: https://developer.apple.com/documentation/coregraphics/cgevent/location
- `CGEventSource.secondsSinceLastEventType(_:eventType:)` (10.4+), read with `.hidSystemState`:
  https://developer.apple.com/documentation/coregraphics/cgeventsource/secondssincelasteventtype(_:eventtype:)
- `AXUIElementCopyElementAtPosition` (10.2+; top-left screen coordinates; z-order hit-test; an application
  element limits it to that app; `kAXErrorNoValue` when nothing is there):
  https://developer.apple.com/documentation/applicationservices/1462077-axuielementcopyelementatposition
- `kAXPositionAttribute` / `kAXSizeAttribute` (read through the existing walk backend), `kAXWindowAttribute`,
  `kAXParentAttribute`: https://developer.apple.com/documentation/applicationservices/axuielement_h
- `CGWindowListCopyWindowInfo` with `.optionOnScreenOnly` (front-to-back order):
  https://developer.apple.com/documentation/coregraphics/cgwindowlistcopywindowinfo(_:_:)
- `kAXSelectedAttribute`, `AXUIElementSetAttributeValue`:
  https://developer.apple.com/documentation/applicationservices/kaxselectedattribute ,
  https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
- `kAXShowMenuAction`, `kAXPickAction` (AXActionConstants.h):
  https://developer.apple.com/documentation/applicationservices/kaxshowmenuaction ,
  https://developer.apple.com/documentation/applicationservices/kaxpickaction
No new dependency. Protocol: v1.13 (`act_result.via`, lockstep; protocol/CHANGELOG.md).

**Security pass (one, 2026-12-23).** HIGH fixed: no pointer (or any rung) after an action that may have landed;
the hit-test may only pass through inert descendants, never an ancestor, and list/table/bar containers are never
clicked. MEDIUM fixed: the aim, window stack and hit-test are re-read right before the gate. Open (backlog):
MEDIUM grant `unreadable-label` rule (brain/hc/safety/grant.py UNREADABLE_ROLES) covers only buttons/links,
while groups, images, text, rows and cells can now act; LOW our own confirm card relies on event-origin fields to
refuse an HID-posted click (a private CGEventSource marker would pin it); LOW a stop's or crash replay's spare
button-up at the HID tap moves the user's pointer to the recorded point.

**Relation to F083 and F130.** F083 (coordinate actions for opaque apps, vision-located, `postToPid` if the spike
passed) is still open: this ADR clicks only AX-located, AX-hit-tested elements, never a model-chosen coordinate,
and never in the background (the app is brought forward first). F130 (opt-in pointer lending with coordinator
serialisation) is still open; this fallback borrows the pointer for one click only (≈ 12 ms plus the restore),
refuses while the user is moving it, and puts it back. A later F130 can wrap this path in its loan.

**Residual risks / needs a live check.** Whether the AX hit-test or the window list ever sees through our
click-through overlay differently than assumed (layer 25 is looked through by rule); whether `.hidSystemState`
mouse-move times include our own HID-posted clicks (only makes the next click wait); apps that ignore a click
without a preceding mouse move (hover-gated menus): the click then reads back `unverifiable`.
