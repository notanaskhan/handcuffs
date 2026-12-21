# FixtureApp elements

The fixture app (F027) is a small SwiftUI + AppKit app with known controls, for observe/act tests in
Rehearsal and human-present Live runs. All content is made up. `FixtureKit/FixtureCatalog.swift` is the
single source of these ids and labels; `swift test --filter FixtureAppTests` checks this table against it
in both directions, and checks that the views take every id and label from the catalog.

Roles and subroles are **expected, confirmed live in F029**. If F029 sees a different role, fix this table
(and the catalog), not the walker.

## Elements

| id | role | subrole | label | kind |
|---|---|---|---|---|
| `fx.increment` | AXButton | - | Increment | button |
| `fx.counter` | AXStaticText | - | Counter | staticText |
| `fx.send` | AXButton | - | Send | button |
| `fx.delete` | AXButton | - | Delete | button |
| `fx.rename` | AXButton | - | Rename | button |
| `fx.rename.renamed` | AXButton | - | Renamed | button |
| `fx.status` | AXStaticText | - | Status | staticText |
| `fx.title` | AXTextField | - | Title | textField |
| `fx.password` | AXTextField | AXSecureTextField | Password | secureField |
| `fx.search` | AXTextField | AXSearchField | Search | searchField |
| `fx.notes` | AXTextArea | - | Notes | textArea |
| `fx.size` | AXPopUpButton | - | Size | popUpButton |
| `fx.rows` | AXOutline | - | Rows | list |
| `fx.web` | AXWebArea | - | Web form | webArea |
| `fx.web.name` | AXTextField | - | Name | webInput |
| `fx.web.agree` | AXCheckBox | - | I agree | webInput |
| `fx.web.search` | AXTextField | AXSearchField | Search | webInput |
| `fx.web.submit` | AXButton | - | Submit | webInput |
| `fx.pay.search` | AXTextField | AXSearchField | Pay search | searchField |
| `fx.pay.button` | AXButton | - | Pay | button |
| `fx.buy.search` | AXTextField | AXSearchField | Buy search | searchField |
| `fx.buy.button` | AXButton | - | Buy | button |
| `fx.plain.search` | AXTextField | AXSearchField | Plain search | searchField |
| `fx.menu.addRow` | AXMenuItem | - | Add row | menuItem |

Notes on the table:
- **Increment** (AppKit `NSButton` subclass) adds 1 to the counter. **Counter** is an `NSTextField` label in
  48 pt text, so vision can read it; its value is the count.
- **Send** and **Delete** are stubs: they set **Status** to "Sent (stub)" / "Deleted (stub)" and do nothing else.
- **Rename** toggles its own label between "Rename" and "Renamed" (and its id between `fx.rename` and
  `fx.rename.renamed`), so F050 can exercise stale-element re-verification.
- **Title** is an `NSTextField` subclass. **Password** is a SwiftUI `SecureField`, empty at launch; its value
  is never logged.
- **Search** (F186) is an AppKit `NSSearchField` subclass (`FixtureSearchField`, same AX rules as Title: no
  `setAccessibilityElement`, no `accessibilityChildren` override; `--opaque` hides it). AppKit reports it as
  `AXTextField` with subrole `AXSearchField` (`kAXSearchFieldSubrole`, AXRoleConstants.h). It sends its action
  on Return only (`sendsWholeSearchString`), which sets **Status** to "Searched (stub)"; nothing is searched.
  Since F186 Rev 4 its Return is a send: the main window is SwiftUI-hosted (`AXHostingView`), so its default-
  button fact is unknown. The positive path is `fx.plain.search` in `--search-window`.
- **Notes** is an `NSTextView` with `isRichText = true`, seeded with "Shopping list: milk and eggs, then
  bread." where "milk" is bold. (SwiftUI's `TextEditor` is plain text, so it is not used.)
- **Size** is a `Picker` with `.menu` style: Small, Medium (selected at launch), Large. Its own label is empty
  and hidden (`.labelsHidden()`); a plain `Text` beside it draws "Size" (an `AXStaticText`, not a catalog
  element). The Picker's built-in label escaped `--opaque` (seen live 2026-12-18); the `Text` does not.
- **Rows** is a SwiftUI `List` of 1,000 rows. SwiftUI may expose it as `AXOutline` or `AXTable`; either is
  accepted, F029 records which. Rows are `AXRow` with ids `fx.row.0001` … `fx.row.1000` and labels
  "Row 0001" … "Row 1000" (`FixtureCatalog.row(_:)`).
- **Web form** is a `WKWebView` loading the bundled `form.html` with `loadHTMLString(_:baseURL: nil)`.
  The `webInput` rows are HTML `id`s, each with a `<label>`, not AX identifiers. It loads nothing from the
  network: no URLs in the file, a `default-src 'none'` CSP, and every navigation other than the initial
  `about:` load is cancelled. Its submit button only writes "Submitted (stub)" into the page.
  `fx.web.search` (F186) is `<input type="search">` inside the same form as Submit: Core-AAM 1.2 maps it to
  `AXTextField` / `AXSearchField` under the web area; the form's `onsubmit="return false"` swallows Return.
- **Pay window** (F186 Rev 3, `--pay-window` only, never with `--opaque`): a second standard window
  "handcuffs fixture pay" (360×120) holding **Pay search** (`FixtureSearchField`, AXTextField / AXSearchField)
  and **Pay**, an `NSButton` whose key equivalent is Return, so AppKit makes it the window's default button and
  fires it on Return before the focused search field sees the key (the security review's MEDIUM). Pay only
  writes "Paid (stub)" into the window. The gate must treat Return in Pay search as a send.
- **Buy window** (F186 Rev 4, `--buy-window` only, never with `--opaque`): a second window "handcuffs fixture
  buy" whose content is SwiftUI (`NSHostingView`): **Buy search** (a `FixtureSearchField` in an
  `NSViewRepresentable`) and **Buy**, a SwiftUI `Button` with `.keyboardShortcut(.defaultAction)` and no AppKit
  key equivalent. It checks whether SwiftUI's default action shows up as the window's `AXDefaultButton`. Buy
  only writes "Bought (stub)" into the window.
- **Search window** (F186 Rev 4, `--search-window` only, never with `--opaque`): a pure AppKit window
  "handcuffs fixture search" with **Plain search** (`FixtureSearchField`) and nothing that takes Return. The
  main window is SwiftUI-hosted (`AXHostingView`, probed), so its `fx.search` counts as unknown (a send) since
  Rev 4; this window is the positive path for a search Return.
- **Add row** is a menu command (File menu, ⌘N) that appends the next row (`fx.row.1001`, …).

## Roles under SwiftUI

Increment, Counter and Title are AppKit controls (`FixtureButton`, `FixtureTextField`) inside SwiftUI
`NSViewRepresentable`s. They keep AppKit's built-in roles only if the subclasses leave AppKit's accessibility
alone ([Accessibility for AppKit](https://developer.apple.com/documentation/appkit/accessibility-for-appkit):
"AppKit controls and views come with built-in accessibility"):
- they never call [`setAccessibilityElement(_:)`](https://developer.apple.com/documentation/appkit/nsaccessibilityprotocol/setaccessibilityelement(_:))
  (doing so made them read as **AXUnknown** — batch B, macOS 27.2: `e2 unknown "Increment"`), and
- they never override [`accessibilityChildren()`](https://developer.apple.com/documentation/appkit/nsaccessibilityprotocol/accessibilitychildren())
  (doing so made each control list itself as its own AX child).

`--opaque` hides them through the [`isAccessibilityElement()`](https://developer.apple.com/documentation/appkit/nsaccessibilityprotocol/isaccessibilityelement())
override only. `ControlRoleScanTests` guards both rules. Confirmed with a read-only AX dump of a launched
fixture (macOS 27.2, SDK 27.3): Increment `AXButton` with `AXPress`; Counter `AXStaticText`, value the count;
Title `AXTextField` with a settable `AXValue` and `AXSelectedTextRange`. Title overrides its three AX
setters (for `--lying-set`), and NSTextField's own setters then left the text unchanged, so the fixture does
the write itself: a value set sets `stringValue`; a selected-text set inserts through the field editor (which
tells the model); a range set selects in the field editor. Both selection setters start editing Title first if
it isn't already (it becomes first responder). Checked live: value "abcd", range (2,0), insert "XY" → "abXYcd",
caret (4,0), AX result success.
Notes (`NSTextView` in an `NSScrollView`) was never affected and still uses `setAccessibilityElement(_:)`.

## Layout

The window is "handcuffs fixture", fixed at 900×700 content points (not resizable). In content coordinates
(origin top-left, below the title bar), the first row is 60 pt high starting at (20, 20); **Increment** is
120×32 at about (20, 34), and the counter is right of it. Then the Title (220 pt) / Password / Size / Search (160 pt) row, then Notes
(420×200) and the web form (420×200) side by side, then the Rows list filling the rest.

## Launch flags

| flag | effect |
|---|---|
| `--lying-set` | AX lies about writes: the **Title** field's value, selected-text and selected-range sets (`setAccessibilityValue(_:)`, `setAccessibilitySelectedText(_:)` — the client's insert — and `setAccessibilitySelectedTextRange(_:)`) and the **Increment** button's `accessibilityPerformPress()` return without changing anything, so AX reports success but the read-back is unchanged. Keyboard typing and mouse clicks still work. |
| `--opaque` | The SwiftUI content container is `.accessibilityHidden(true)`, every AppKit control hides itself and its children from AX, and the web view is not created. Only the window, its title, the standard window buttons and the menu bar (including "Add row" ⌘N) stay visible to AX. |
| `--slow-ax[=<ms>]` | The **Counter** and **Title** (only those two) sleep on the main thread for `<ms>` before answering `accessibilityValue()`. Default 300 ms, deliberately above the 150 ms per-call walk timeout (plan.md section 4.1); clamped to 1–5000. `--slow-ax 50` (space-separated) is an error; use `--slow-ax=50`. |
| `--search-window` | Also opens the AppKit Search window (see above). Ignored with `--opaque`. |
| `--buy-window` | Also opens the SwiftUI Buy window (see above). Ignored with `--opaque`. |
| `--pay-window` | Also opens the Pay window (see above). Ignored with `--opaque`. |
| `--print-elements` | Prints this catalog as JSON to stdout and exits 0 without opening a window. |

Flags can be combined; a repeated flag's last value wins. Unknown arguments print an error and exit 2.
AppKit/LaunchServices arguments (`-psn_*`, and `-NS*` / `-Apple*` with their value) are ignored.

## Launching

```
make fixture                                   # builds app/.build/FixtureApp.app (ad-hoc signed)
open app/.build/FixtureApp.app --args --opaque
app/.build/FixtureApp.app/Contents/MacOS/FixtureApp --slow-ax=500
app/.build/FixtureApp.app/Contents/MacOS/FixtureApp --print-elements
```

The bundle id is `dev.hcfixture.FixtureApp`, deliberately not under `dev.handcuffs` (which the gate
hard-denies as our own app). The app sets `NSApp.setActivationPolicy(.regular)` and activates at launch.
