# Spike: background mode (Stage −1)

Question: can ONE agent act reliably in the background across common real apps?
Status: **part 1 (read-only) done 2026-12-16, incl. native apps + visible-only walk. Part 2 (live actions) run 2026-12-16 on agent-created throwaway targets in 5 apps; Cursor live test not run (blocked by auto-mode guard — it is the user's working app).**

Probes (throwaway, never promoted): `spikes/background/probe_read.swift` (walks AX tree, prints counts/roles only, skips secure fields, posts no input) and `spikes/background/probe_enable.swift` (sets `AXManualAccessibility` on Electron apps).
Machine: macOS (Darwin 27.2), one 1800×1169 display, Stage Manager on. Probe host: Cursor 3.34.23 (which reports its app name as "Grok Build").

## Results — read-only

| App (tech) | Elements | Pressable | Text fields | Named % | Walk ms | Notes |
|---|---|---|---|---|---|---|
| WhatsApp (native AppKit) | 66 | 44 | 1 | 66% | 117–170 | Usable as-is. |
| Cursor (Electron), default | 24 | 6 | 0 | 16% | 16 | Tree hidden. |
| Cursor (Electron), `AXManualAccessibility=true` | ~500 | 179 | 3 | 31% | 75 | 20× more elements; depth 37. Main-process RSS unchanged (180 MB). |
| Granola 7.934.3 (Electron), default | 12 | 3 | 0 | 16% | 50 | Tree hidden. |
| Granola, `AXManualAccessibility=true` | 13 | 3 | 0 | 15% | 52 | Flag accepted (0) but no effect. |
| Granola, `AXEnhancedUserInterface=true` | 13 | 3 | 0 | 15% | 53 | Returns −25208 (not implemented). |

Repeated 3× after enabling; counts stable (±2), walk times stable.

### Native apps, full walk vs visible rows only (`--visible`), 2 runs each

| App | Elements (full) | Walk ms (full) | Elements (visible) | Walk ms (visible) | Dominant roles (full) |
|---|---|---|---|---|---|
| Notes | 1,123 | 7,800–10,500 | 163 | 170–280 | StaticText 424, Image 300, Row 222 |
| Activity Monitor | 5,000 (capped) | 4,200–5,100 | 180 | 240–270 | TextField 4,282, Row 714 |
| System Settings | 201 | 330–1,260 | 146 | 150–200 | Row 51, Cell 51, Button 43 |
| Finder | 181 | 170–210 | 132 | 65–75 | — |

Mail, Safari, Chrome, Preview, Terminal: running but no window on this Space (0 elements).
Activity Monitor's table cells report as `AXTextField` (not editable), so "text fields" counts overstate editable inputs.

## Findings

1. **Accessibility permission is per host app, and Full Disk Access is irrelevant.** The probe inherits trust from the terminal's host app (Cursor). Onboarding must ask for Accessibility specifically and tell the user to relaunch.
2. **Only windows on the current Space are reachable.** Apps on another desktop, in full-screen, minimized, or parked in the Stage Manager strip return zero AX windows (`kAXWindowsAttribute` empty, `kCGWindowIsOnscreen` false). "Background" for us means *behind other windows on the same Space*, not on another desktop. The planner must detect this and tell the user, not fail silently.
3. **Reading never steals focus.** Frontmost app was the same before and after every run.
4. **Electron apps need `AXManualAccessibility` set, and some still stay opaque.** Cursor goes from useless to rich with the flag; Granola doesn't respond to either flag. We need a per-app capability check at runtime and a fallback (screenshot + vision, coordinate actions) for opaque apps.
5. **Walk cost is small only if we skip offscreen rows.** Full walks of list-heavy apps are seconds (Notes ~8–10 s, Activity Monitor ~5 s at the 5,000 cap; 1–7 ms per element). Walking only `kAXVisibleRows` for tables/outlines brings every app tested under 300 ms. With that rule a fresh element table per step is affordable; caching is an optimisation, not a requirement.
7. **The element table must be visible-first.** Rows outside the viewport are the bulk of the cost and usually irrelevant; fetch them on demand (scroll or targeted search) rather than up front. Also cap per-call time (1 s messaging timeout is too generous for a speed-first agent).
6. Label coverage is uneven (15–66% named). Element tables need role + position + nearby text, not just titles.

## Part 2 setup (live, human present)

Probe: `spikes/background/probe_act.swift App (--press LABEL | --set TEXT) [--live]`. Dry-run by default. Acts only inside a window whose title contains `handcuffs-spike`, or (for `--set`) on a field whose text already starts with it; refuses anything else (checked against unmarked Notes and Finder: refused). Uses AX only — no synthetic keyboard/mouse events. Reports AX result, call latency, read-back, and whether the frontmost app changed. Fixture: `spikes/background/fixtures/handcuffs-spike.html` (button + input for Safari).

## Results — live actions (part 2)

Targets created by the agent (files opened with `open -g`, note and draft via AppleScript), all marked `handcuffs-spike`, deleted afterwards. Probe host Cursor was frontmost throughout every action.

| App | Action | AX result | Call ms | Effect verified | Focus stolen | Undo (Edit > Undo via AX) |
|---|---|---|---|---|---|---|
| Mail (draft) | set field text | 0 | 1.6–5.2 | yes (read-back) | no | menu item disabled — not undoable |
| TextEdit | set text area | 0 | 0.5 | yes | no | disabled — not undoable |
| Notes | set note body | 0 | 3.6 | yes (AppleScript sees new body) | no | disabled — not undoable |
| Safari (web page) | press button | 0 | 2.2 | yes (counter 0→1→2) | no | — |
| Safari (web input) | set field text | 0 | 0.1 | **no — value unchanged** | no | — |
| Finder | press view radio (icon/list) | 0 | ~104 | yes (tree changed and back) | no | — |
| Cursor (Electron) | set editor text | — | — | not run | — | — |

## Findings — part 2

8. **Background AX actions work and never stole focus** in any app tested (Mail, TextEdit, Notes, Safari, Finder). Calls take 0.1–5 ms, except Finder's synchronous press (~100 ms).
9. **Success codes lie.** Safari returned 0 for setting a web input but nothing changed. Every action must be verified by reading the target back; if the effect isn't there, the step failed (and needs a fallback, e.g. focus + typed input, which is a foreground action).
10. **AX text edits bypass the app's undo stack.** Edit > Undo stayed disabled after every AXValue set. We must keep our own undo journal (old value → restore via AX) for anything we change; we cannot rely on the user's ⌘Z.
11. **AXValue replaces the whole value.** In Notes this dropped the title line and formatting. Prefer inserting at a range (`AXSelectedTextRange` + `AXSelectedText`) over replacing the full value; measure this next.
12. **Stage Manager is the main blocker for "background".** Windows opened in the background (`open -g`) go straight to the strip and expose zero AX windows. An app becomes reachable only after being activated once; it then stays reachable behind the frontmost app, but only the last few activated apps do (after activating 4 others, Mail dropped out again). Practical options: ask users to turn Stage Manager off for background mode, or accept a brief activation to bring the app onto the stage (focus change, must be disclosed). Not yet tested with Stage Manager off (would change the user's settings).
13. **Automation (AppleScript) needs its own per-app permission prompt** (Cursor → Notes/Mail/TextEdit/Safari/Finder) and blocks until the user clicks. Onboarding must account for this if we use AppleScript anywhere; AX alone needed no extra prompts.
14. **Electron editors don't expose their text.** Cursor's editor AXTextArea reports an empty value even with the file open, so read-back verification is impossible there; opaque/partial apps need the vision path for verification too.

## Not yet measured

- Cursor/Electron live set and press (needs the user's go-ahead; it's the app they work in).
- Range insertion (`AXSelectedText`) vs whole-value replace; whether it is undoable.
- Background behaviour with Stage Manager off.
- Screen capture of occluded windows (needs Screen Recording; ScreenCaptureKit) — also needed to read window titles via CGWindowList.
- Cost of `AXManualAccessibility` on renderer memory/CPU (only main-process RSS checked).
