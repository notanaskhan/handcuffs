# 0053 — The confirmation pop-up in the menu-bar app

**Status:** proposed (F153, 2026-12-18). Contract: docs/sprints/F153.md (Rev 1, Rev 2, Rev 2.1; approved by the
evaluator with Rev 2.1). Accepted when F153 passes. Stands in for F112 at launch (launch.md L10).

**Context.**
- App trees cancelled every confirmation (`AppTreePrompter`), so in the app a confirm-class step could never run.
  The terminal card (F043/F138/F183, ADRs 0027/0035/0046) is the model, but the app has no terminal.
- F044's security review: a heads-up countdown that goes ahead on silence is consent only on a card the user can
  see, so the terminal never counts down. F102: voice must never answer a card. F138 (a): the judge accepts only
  exact answers. F185: a replaced task's cards are cancelled, never approved.
- App trees are Rehearsal until F120 (the Live switch). The card can only appear in a Live tree.

## Decisions

1. **App channel 1.3** (first merge wins with F185/F109; CHANGELOG): `confirm_show` / `confirm_close` (brain →
   app), `confirm_view` / `confirm_reply` (app → brain); result reasons `declined`, `confirm_timeout`.
   - Trusted fields come from brain code only: the ActionLine rendering, rule ids with the fixed WHY table, the
     gate's own launch bundle id (pattern-checked, F138 (b)), ids, counts, the tier and `limit_ms` (constants).
   - **The free-text exception widens** (after `heard`, ADR 0043): agent and app names, the target label and the
     text are untrusted, escaped by the brain with the terminal card's escaping, and refused by the app if
     anything invisible or layout-changing is left (`CardText.isClean`; a refused card is an invalid line, which
     stops the tree). Display only; neither side logs or stores them (canary tests, Swift scan G-C8). No claim is
     made about memory after a card closes.
2. **`AppPrompter` and typed answers through the one judge.** The app tree's ConfirmQueue asks through
   `hc.app.prompter.AppPrompter`, which returns a typed `PanelAnswer` (never bytes). `judge` / `judge_heads_up`
   gain one branch each: YES approves a must card only, NOW a heads-up only; NO/CANCEL decline; EXPIRED is the
   timeout on a must card and other input on a heads-up (a client expiry never stands in for the brain's
   countdown). Approvals carry the request's ids, never the reply's.
   - **Deviation from the F112 note** ("yes → Approved on both tiers"): `yes` on a heads-up card cancels,
     because `ConfirmQueue.confirm()` requires a `HeadsUpApproved` for a heads-up request. The heads-up card has
     no Yes button.
   - Reply rules, first match wins: a retired card id is dropped (the active card untouched); a second reply for
     the active card is ignored; any other id cancels the active card; then the ids must match, the card must be
     shown and not hidden, and yes/now must come at least ARM_S = 0.5 s after the latest `shown`. A
     `confirm_view` for any other card is ignored. A must card not shown within 2 s cancels. A heads-up counts
     down from its first `shown`; any `hidden` after that cancels it for good.
3. **One queue per app task**, registered with the tree's StopSwitch for the task's life
   (`StopSwitch.unregister_queue` at task end; with F185 also the TaskScope).
4. **Heads-up only on the pop-up.** `LiveConfirm` takes a tier policy: `must_only` (default, `hc run`) or
   `hc.app.confirm_tier.pop_up_tier` (`tier_for`), passed only by `app_tasks` (guardrails G-C5/G-C7). The
   `confirm_now` action path is now wired (`LiveConfirm.resolve`).
5. **F120's two seams.** `Tree.live()` returns `False` and `Tree.act_sender(link)` returns `None`, literally
   (G-C6: no config field, argument, environment, class attribute, subclass, setattr or `__dict__` write may feed
   them). Tests override them on the instance only. So in production no app-tree decision is Live and no card is
   ever shown until F120 replaces them.
6. **The panel** (`HCAppUI.ConfirmPanel`): style mask exactly `[.nonactivatingPanel, .borderless]`;
   `canBecomeKey` / `canBecomeMain` false; `isFloatingPanel`, then level `.statusBar + 1` (above the F069 cursor
   and the F180 bar, below `.popUpMenu`, so our Stop menu still covers it); all Spaces, full-screen auxiliary,
   transient, out of the cycle. Shown only with `orderFrontRegardless()`; it never takes the keyboard from the
   user's app. Placed top right of the screen under the pointer (else main, else the first).
7. **Approval is only a real pointer click.** The buttons are views (`ConfirmButton`), not controls: no
   target-action, no key equivalent, `accessibilityPerformPress()` returns false. A click answers only when
   `ClickGate` accepts it: mouse-down and mouse-up on the same button, the up inside it, both in the same arm epoch
   (arming 0.6 s after the panel is visible, reset by every hide; epochs never repeat across cards, and a
   recorded mouse-down is forgotten on every layout and hide: security review MEDIUM), both are single clicks,
   and both events pass `ConfirmOrigin`
   (event source pid 0 and the HID-system state id 1) and `ConfirmAssist` (user data 0, mouse subtype 0). The app
   arms at 0.6 s, above the brain's 0.5 s, so a click the app accepts is never refused for the dwell.
   No and Cancel are armed too, so on a 3 s heads-up the user has about 2.4 s (3 s minus the 0.6 s arming)
   to cancel by click; Esc Esc and Stop cancel at any time.
8. **Hide first.** The menu's Stop hides every card before the stop byte; the brain's `confirm_close{stopped}`
   (sent in the prompter's `finally` when a stop cancels the ask; before `ended`) hides every card in the same
   call; so do `ended`, a gone tree and quit. Nothing is replied on a hide. The client's double Esc reaches the
   app as `confirm_close{stopped}` (the brain never sends `state{stopping}`).
9. **Submits are refused while a card is up** (`SubmitRule`, the task bar and push-to-talk alike: "Answer the
   confirmation first."). The rule comes before F185's replace rule.
10. **Rehearsal** `would_ask` / `would_heads_up` steps count as planned (the bar shows their own lines); the result
    no longer says `confirm_unavailable` for a plan nothing was sent for.

## Residuals (for the human; batch B measures)
- **Event origin.** The headers document fields 41 (`kCGEventSourceUnixProcessID`, "the event source Unix process
  ID") and 45 (`kCGEventSourceStateID`) but not their values for hardware clicks. The default rule is strict and
  fails closed (Yes never works if it is wrong; batch B C2 shows it at once). C4 measures: (a) a default
  `CGEventPost` from a scratch `handcuffs-spike` script outside the repo; (b) a HID-state source with field 41 set
  to 0; (c) `postToPid` with the same; (d) an in-process `NSEvent` (refused in the offline test
  `anInProcessSyntheticClickIsRefused`). **If (b) or (c) passes, F153 is blocked and goes to the human; the rule
  is never widened silently, and any widening needs a security re-review.**
- **Event taps.** A process holding an active event tap (Accessibility or Input Monitoring trust) can change or
  inject events in flight, including a real click's fields. No app can detect that; it is the trust level of any
  key logger.
- **Assistive input.** VoiceOver (accessibility press: refused), Voice Control, Switch Control, Mouse Keys, dwell
  clicks (Accessibility Keyboard, Head Pointer) and Full Keyboard Access (unreachable: the panel is never key).
  C5b measures each. A method that can't be told apart from a hardware click is recorded here, per method, for the
  human to decide, and F153 does not pass until then. Users of these methods cannot approve in v1 (a follow-up
  with its own review).
- **Live progress lines.** The bar's progress feed reads Rehearsal records only, so in a Live tree a `held` /
  `ready` record counts as `internal` (the e2e tests show the act went out and the result says
  `failed/internal`). F120 teaches the feed Live.

## Sources (checked 2026-12-18; Command Line Tools SDK MacOSX 27.3)
- `CGEventTypes.h:352` `kCGEventSourceUnixProcessID = 41`, `:356` `kCGEventSourceUserData = 42`, `:368`
  `kCGEventSourceStateID = 45`, `:174` `kCGMouseEventSubtype = 7`, `:481-483` source state ids (private −1,
  combined session 0, HID system 1). https://developer.apple.com/documentation/coregraphics/cgeventfield
- `NSEvent.h:403` `CGEvent` ("If there is no CGEventRef corresponding to the NSEvent, -CGEvent will return NULL").
  https://developer.apple.com/documentation/appkit/nsevent/cgevent
- `NSWindow.h:638` `occlusionState`, `:991` `NSWindowDidChangeOcclusionStateNotification`.
  https://developer.apple.com/documentation/appkit/nswindow/occlusionstate
- `NSView.h:225` `acceptsFirstMouse:`. https://developer.apple.com/documentation/appkit/nsview/acceptsfirstmouse(for:)
- `NSAccessibilityProtocols.h:39` `accessibilityPerformPress`.
- `CGWindowLevel.h:74-75` `kCGStatusWindowLevel` 25, `kCGPopUpMenuWindowLevel` 101.
- `NSWindow.StyleMask.nonactivatingPanel`: ADR 0036 / 0049.

## Update 2026-12-22 (music-fixes, human report: clicking Yes "wasn't registering")
- **Root cause:** `ConfirmButton`'s title is an `NSTextField` subview covering most of the button
  (`bounds.insetBy(dx: 4, dy: 7)`), so AppKit's hit test sent a click on the word "Yes" to the label; the
  button's own mouseDown/mouseUp (and so `ClickGate`) never ran, and the card ran out (the brain's `confirm`
  span: `timeout` after 30 s). Fixed: `ConfirmButton.hitTest` returns the button itself for any point inside it
  (`aClickAnywhereOnAButtonReachesTheButton`, red before the fix).
- **Widened, for review:** `ConfirmAssist` (and `LiveClick`) now accept mouse subtype 3
  (`NX_SUBTYPE_MOUSE_TOUCH`, IOLLEvent.h; `NSEventSubtypeTouch`) besides 0: the subtype a built-in trackpad's
  mouse events are documented to carry. Tablet point / proximity (1, 2) and any other value are still refused,
  and the origin rule (pid 0, HID state) is unchanged, so a posted touch-subtype event is still refused. Not
  measured on hardware yet (batch B C2 was never run); `swift run hc-card-check` prints the facts of a real
  click (G-C8 keeps the app itself from logging them).
