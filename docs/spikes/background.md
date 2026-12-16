# Spike: background mode (Stage −1)

Question: can ONE agent act reliably in the background across common real apps?
Status: **part 1 (read-only) done 2026-12-16, incl. native apps + visible-only walk. Part 2 (live actions on throwaway docs) probe ready, not yet run live.**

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

## Not yet measured (part 2)

- Pressing buttons / setting text in a background app without changing frontmost (AXPress, AXValue set) — Notes, Safari, Finder, Mail draft, one Electron app. Throwaway documents only, human present.
- Whether text set via AXValue registers in each app (undo stack, autosave).
- Native apps not yet probed: Notes, Safari, Mail, Finder windows, System Settings (they were off-Space during this run).
- Screen capture of occluded windows (needs Screen Recording; ScreenCaptureKit).
- Cost of `AXManualAccessibility` on renderer memory/CPU (only main-process RSS checked).
