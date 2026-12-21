# 0052 — A plain Return in an AX search field or a pinned browser address bar is navigation, not a send

**Status:** proposed (F186 contract Rev 2.1, approved 2026-12-18). Accepted when F186 passes.

## Context
- Human decision 2026-12-18 "Search boxes aren't sends" (launch.md, spec S-2a). Found live: in Chrome, "search
  YouTube for lo-fi music" planned `put` + `keys return`, and with Sends off the label stage denied the Return.
- Until now every `keys return` was classified SEND (`keys:send:return`), and observation elements carried only
  the AX role. A native `NSSearchField` reports role `AXTextField` with subrole `AXSearchField`, so the brain
  couldn't see a search field.
- Coordinator calls (progress.md 2026-12-18): **L20 strict** (a combo box counts only with subrole
  `AXSearchField`), **L21 Sends-on unchanged** (the always-confirm send card stays when Sends is on).
  Coordinator choice in the contract review: an in-page search field always asks.

## Facts checked (no live probe)
- `kAXSearchFieldSubrole = CFSTR("AXSearchField")`: `HIServices.framework/Headers/AXRoleConstants.h` line 425;
  AppKit `NSAccessibilitySearchFieldSubrole`: `NSAccessibilityConstants.h` line 583 (no availability limit).
  `kAXSecureTextFieldSubrole = "AXSecureTextField"`: line 408. SDK: Command Line Tools MacOSX27.3.sdk (build
  26C57), macOS 27.2.1 (26B131).
- `NSAccessibilityWebAreaRole` is declared `API_AVAILABLE(macos(26.0))` (line 555). The walker compares the raw
  role string `"AXWebArea"`, as it already did, so no new API is used.
- W3C Core-AAM 1.2 (CRD 2026-12-16, https://www.w3.org/TR/core-aam-1.2/): ARIA `searchbox` / `input type=search`
  → AXTextField + AXSearchField; `combobox` → AXComboBox with no subrole; the search landmark → AXGroup /
  AXLandmarkSearch. All page-controlled.

## Decisions
1. **One rule, `hc.safety.search_return.search_kind`**, called by the classifier (`intent._keys`) and the label
   stage. It returns `keys:search-return`, `keys:omnibox-return` or None (send). It is pure and never raises.
   A guardrail keeps every other module from deciding on `subrole` / `in_web`.
2. **What qualifies.** Every one of these must hold:
   - the combo is exactly one key, `return` or `enter`, with no modifier and no empty part;
   - the focus read succeeded;
   - the focus isn't secure (by flag, role or subrole);
   - its context is exactly `none` (no sheet, dialog, popover or consent);
   - `in_web` is a bool.

   It must then be either:
   - **a search field:** role `AXSearchField`, or `AXTextField` / `AXComboBox` with subrole exactly
     `AXSearchField`. In a known browser outside the web area, the field's text must also pass the value check
     (R2-1: a browser-native field may navigate);
   - **or a pinned address bar:** exact bundle id, role, subrole and label from a read-only probe fixture, with
     `in_web` false, and a field text that passes the value check.
3. **The value check.** NFKC, case folding, and removal of every C* / Z* and space character. The result must be
   non-empty and start with no scheme other than `http` / `https`. Anything else, or an unknown value, is a send.
4. **Still asks.** Every other stage still runs. On the search path the classifier flags:
   - an in-page field (`web-search-field`; R2-2: never a silent allow in any app);
   - letters our English word sets can't read;
   - an oversized label.

   Any of these gives `always_confirm.uncertain`. A native search field in an app whose UI language isn't
   English gets `always_confirm.non_english_field`. The address bar gets no language card: its pin holds the
   browser's English label, so a localized browser doesn't match and stays a send.
5. **L21.** With Sends on (or labels unknown) a qualifying Return keeps today's `always_confirm.send` card. With
   Sends off it is allowed. For a search Return, Sends on is therefore stricter than Sends off. The human may
   change this to "navigation in every profile" by removing one branch in `AlwaysConfirmStage`.
6. **Wire (protocol v1.9).** Observation elements gain the required, nullable keys `subrole` and `in_web`, from
   the walk's existing subrole read and inherited ancestry. They aren't fingerprint inputs and aren't rendered.
   Under lockstep an older client is refused at hello. Brain-built rows default both to None (send).
7. **Address-bar pins ship empty.** `hc.safety.omnibox_pins.PINS` is filled only from batch B's read-only
   `hc-focus-probe` fixtures. Until then every browser Return stays a send. The identifier and ancestry are
   recorded for reference, not matched: the wire doesn't carry `AXIdentifier`. If the address field has no
   label, shares its facts with another native field, or reports subrole `AXSearchField`, the builder stops and
   escalates.

8. **A window default button keeps Return a send (Rev 3, security review MEDIUM).** AppKit sends a key
   equivalent to the window before the focused field gets the key. An AppKit button whose key equivalent is
   Return (`NSWindow.defaultButtonCell`) therefore fires on Return even while a search field is focused. The walker reads each root window's `kAXDefaultButtonAttribute`
   (`AXAttributeConstants.h`, MacOSX27.3.sdk) once and sends it on every row of that window as
   `window_default_button`. A failed read, or a value that isn't an element, is null. `search_kind` is a send
   unless the value is exactly false, so the label stage keeps `sends` and the default-button `unsure`, exactly
   as before F186. Probed read-only on FixtureApp `--pay-window` (macOS 27.2.1): AXDefaultButton is an element,
   `window_default_button` true.
11. **SwiftUI-hosted windows are unknown (Rev 4, security re-review MEDIUM).** SwiftUI's
    `.keyboardShortcut(.defaultAction)` does **not** show up as `AXDefaultButton`. Probed read-only on
    FixtureApp `--buy-window` (macOS 27.2.1, SDK 27.3): focus `fx.buy.search`, ancestry AXTextField /
    AXSearchField → AXGroup / **AXHostingView** → AXWindow / AXStandardWindow, and the window's AXDefaultButton
    is missing although "Buy" is `.defaultAction`. Without a guard the fact read false and failed open. The
    walker now marks every row of a root window unknown (`window_default_button` null, a send) when it saw any
    node with subrole `AXHostingView` in that window, or when the walk stopped or was cut there. Probed after
    the fix: Buy window null, AppKit `--search-window` false, `--pay-window` true. Consequence: a search Return
    in any SwiftUI-hosted window (FixtureApp's main window included) stays a send. Whether the Chrome and Safari
    address bars sit in such windows is answered by batch B B1.
9. **Launchers and unknown apps (Rev 3 LOW).** Return in Raycast, Alfred, LaunchBar, Spotlight or Xcode (bundle
   ids casefolded, exact) runs the top result, so it stays a send. A target without a bundle id string is a send
   too.
10. **`@` shortcuts (Rev 3 LOW).** An address-bar or browser search value that starts with `@` (after
    normalisation; Chrome's `@bookmarks`, `@history`, `@tabs`) is a send.

## Residual risks (proposed, awaiting the human)
- **Default buttons the AX tree doesn't report.** A key equivalent on a control that isn't the window's default
  button cell (a custom `performKeyEquivalent:` or a menu item bound to Return) can still fire first. A search
  Return there is navigation in our model. Backlog (coordinator 2026-12-20): re-read the default button at act
  time, scan the menu bar for Return key equivalents, cover Quicksilver and unknown launchers.
- **Embedded web engines that don't expose `AXWebArea`.** `in_web` is true only under an `AXWebArea`. An app that
  embeds web content under some other role (a custom engine, some CEF builds) reports its in-page fields as
  outside the web, so a page-set `role=searchbox` there is a native search field to us. Such apps aren't on an
  allowlist and aren't detected. Proposed as a residual, awaiting the human; the in-page card (decision 4) covers WebKit, Chromium and
  Electron, which do expose `AXWebArea`.
- **Page-set roles (S-10).** A hostile page can mark a comment box `role=searchbox`. Its Return is never
  silently allowed, though: it gets a must-approve card (decision 4). What remains is one approved Return
  into a mislabelled box, and the card doesn't name it as a send.
- **Command launchers.** A native search field in Raycast, Alfred, Xcode's Open Quickly or a Spotlight-style
  panel runs its top result on Return, which can launch an app, run a script or open a URL. Many launcher
  panels aren't standard windows (context `dialog` → send), but this isn't guaranteed. Proposed for the
  planner: a launcher bundle denylist.
- **The address bar's default match.** Return opens the default suggestion, which can differ from the field
  text: a bookmark, a history match, a keyword search, or a bookmarklet chosen by name. The value check sees
  only the field text.
- **Autocomplete after observe.** The value is read at observe time. The ticket binds the focus fingerprint,
  not the value. Chrome and Safari don't inline-autocomplete `javascript:` URLs.
- **Browser updates.** A renamed label or a role change fails closed (send) until the browser is re-probed.
- **Fingerprint scope.** The fingerprint covers neither subrole nor `in_web`. An element swap that keeps role,
  label, frame and path but changes only the subrole isn't caught. A move into or out of a web area changes
  the path.
- **Stale focus.** A Return planned in the same turn after a `put` is judged with an unknown focus and stays a
  send (F030). The demo path is F068's turn loop.

## Note (merge with main, 2026-12-21)
Decision 5 (L21: a Sends-on search Return keeps the send card) is superseded by spec S-2a as amended
2026-12-20 (ADR 0055, smooth by default): a search Return needs no tap in any profile. The code still behaves
as decision 5 says until F187 lands. The wire version is now v1.10 (F185 took v1.9).
