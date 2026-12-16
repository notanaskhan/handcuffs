# Spike: background mode (Stage −1)

Question: can ONE agent act reliably in the background across common real apps?
Status: **part 1 (read-only) done 2026-12-16. Part 2 (live actions on throwaway docs) not started.**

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

## Findings

1. **Accessibility permission is per host app, and Full Disk Access is irrelevant.** The probe inherits trust from the terminal's host app (Cursor). Onboarding must ask for Accessibility specifically and tell the user to relaunch.
2. **Only windows on the current Space are reachable.** Apps on another desktop, in full-screen, minimized, or parked in the Stage Manager strip return zero AX windows (`kAXWindowsAttribute` empty, `kCGWindowIsOnscreen` false). "Background" for us means *behind other windows on the same Space*, not on another desktop. The planner must detect this and tell the user, not fail silently.
3. **Reading never steals focus.** Frontmost app was the same before and after every run.
4. **Electron apps need `AXManualAccessibility` set, and some still stay opaque.** Cursor goes from useless to rich with the flag; Granola doesn't respond to either flag. We need a per-app capability check at runtime and a fallback (screenshot + vision, coordinate actions) for opaque apps.
5. **Walk cost is small** (16–170 ms for trees up to 500 elements), so a fresh element table per step is affordable; caching is an optimisation, not a requirement.
6. Label coverage is uneven (15–66% named). Element tables need role + position + nearby text, not just titles.

## Not yet measured (part 2)

- Pressing buttons / setting text in a background app without changing frontmost (AXPress, AXValue set) — Notes, Safari, Finder, Mail draft, one Electron app. Throwaway documents only, human present.
- Whether text set via AXValue registers in each app (undo stack, autosave).
- Native apps not yet probed: Notes, Safari, Mail, Finder windows, System Settings (they were off-Space during this run).
- Screen capture of occluded windows (needs Screen Recording; ScreenCaptureKit).
- Cost of `AXManualAccessibility` on renderer memory/CPU (only main-process RSS checked).
