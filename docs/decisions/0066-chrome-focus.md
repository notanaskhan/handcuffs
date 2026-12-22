# 0066 — Chrome with no reported focus: no-text shortcuts pass, and Chrome's address bar is pinned

**Status:** accepted (branch chrome-focus, 2026-12-22; merged without deep review, human 2026-12-22).
Amends ADR 0052 / F186 D8 (the first production pin) and the hard-deny secure-field rule (F018).

## Context

In Live, "Open Chrome and search YouTube for lo-fi music" stopped at "Not allowed: press keys in Chrome":
every `keys` action was denied `deny.secure_field` / `secure-unknown`, because the observation carried no
focused element.

What we measured (read-only, 2026-12-22, Chrome 159.0.8154.113, macOS 27.2.1, Cursor frontmost):

- `hc-focus-probe --bundle com.google.Chrome` → `"focused_row": null`, `walk_truncated: true` (the tree is
  there: 400 rows, both address bars).
- On Chrome's application element: `AXFocusedUIElement` → `-25212` (kAXErrorNoValue); `AXFocusedWindow` and
  `AXMainWindow` → an element; the focused window's own `AXFocusedUIElement` → `-25205` (unsupported).
- `AXManualAccessibility` → `-25205` (unsupported, not settable). `AXEnhancedUserInterface` reads `0`, reports
  settable, and a balanced set (`true`, then `false` 7 s later) returned `-25208` (not implemented) both times;
  the app's focused element stayed `-25212` at 0.5 s, 3 s and 7 s, and the value read back `0`.
- ADR 0062's own Live record (F194) shows Chrome reporting its focused address bar while Chrome was in front.

So Chrome reports focus only while it is the active app: with no key window there is no focused element. The
accessibility tree itself is already on (Chrome turns on basic mode when an assistive client reads its
attributes, Chromium change 34d5b59 "Refine a11y detection and enablement on macOS Sonoma").

## Decision

1. **No `AXEnhancedUserInterface` write.** It doesn't make a background Chrome report focus (measured above),
   ADR 0017 bans it (VoiceOver owns it, it changes AppKit behaviour such as window animation, and Chrome
   answers it by turning on full screen-reader mode, which costs memory), and Chrome doesn't implement
   `AXManualAccessibility` at all (Chromium's `chrome_browser_application_mac.mm` handles only
   `AXEnhancedUserInterface`; Electron's `electron_application.mm` adds `AXManualAccessibility`). F065's
   Electron lease is unchanged and still applies only to Electron bundles.
2. **Hard-deny: no-text shortcuts with no reported focus.** When the resolver answered and reported **no**
   focused element, these chords pass the secure-field rule: cmd + one of `l t n w r f g 1-9 left right`,
   cmd+shift + one of `t n w r g`, `ctrl+tab`, `ctrl+shift+tab` (`hard_deny.NO_TEXT_SHORTCUTS`, code, not rules
   data). None inserts text, pastes, cuts, copies, selects, undoes, deletes, submits or presses, so none can put
   a secret into a password field or take one out. Unchanged: a known secure focus still denies them
   (`secure-target`); a resolver error is still `secure-unknown`; printable keys, space, delete, paste
   (`cmd+v`, `cmd+shift+v`, `cmd+alt+shift+v`), Return/Enter with any modifier, `cmd+a/c/x/z/d/q`, every ctrl
   or alt chord other than the two tab chords, and anything unparseable stay denied with an unknown focus.
   Every later stage still judges the chord: `cmd+l`, `cmd+t`, `cmd+n`, `cmd+f`, `cmd+g` are `keys:safe`
   (allow), `cmd+w` is a close (F195), `cmd+r` and `cmd+1-9` are `keys:unlisted` and still ask.
3. **Chrome's address bar is pinned** (`omnibox_pins.CHROME_159`): `com.google.Chrome`, `AXTextField`, no
   subrole, label `Address and search bar`, from the read-only walk recorded in
   `tests/fixtures/omnibox/chrome-159.0.8154.113-macos27.2.1.json` (both windows' bars, `in_web` false, not
   secure, `window_default_button` false). F186's other conditions are unchanged (plain Return, `in_web`
   false, no modal, no default button, not secure, a web value: no `javascript:`, no `@` shortcut, not empty),
   so a Return after a typed query in Chrome's address bar is navigation and runs with no card (the human's
   2026-12-18 "search boxes aren't sends"). The pin matches the English label only; a localized Chrome stays a
   send. Safari has no pin (it wasn't running, and pins are never guessed).

## Deviation from F186 B1

B1 asked for a focused probe (the human clicks the bar). A background Chrome reports no focus, so the facts come
from the same walker's row for the bar instead: role, subrole, label, `in_web`, container and secure are the
walker's facts either way, and they are what the pin matches. The D4 stop check (another native field with the
same facts) saw no other native text field; the find bar wasn't open.

## Not fixed here (follow-up)

A Chrome window that is on screen but not frontmost is never brought forward (F053 brings an app forward only
when it is `off_stage`), so its keys are still judged without a focus and posted to an inactive Chrome. Typing
and Return there stay denied by design. Proposed: bring the target forward through the gate before a turn whose
plan has `keys`, when the target isn't the frontmost app (needs a frontmost fact in the observation).

## Docs, checked 2026-12-22

- https://chromium.googlesource.com/chromium/src/+/main/chrome/browser/chrome_browser_application_mac.mm
- https://chromium.googlesource.com/chromium/src/+/34d5b59a67da7b0ea1a3eb90835467eb63e7262e
- https://www.electronjs.org/docs/latest/tutorial/accessibility
- https://developer.apple.com/documentation/applicationservices/kaxfocuseduielementattribute
- https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
