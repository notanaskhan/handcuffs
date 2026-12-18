# 0001 — Stage Manager and windows the agent can't reach

Date: 2026-12-16 · Status: accepted (spike-level; planner may refine)

## Context
Spike part 2 (`docs/spikes/background.md`, finding 12): with Stage Manager on, windows that are not on the current stage expose no AX windows, so the agent can neither read nor act on them. An app becomes reachable after it has been frontmost once, and stays reachable behind the frontmost app for a while (until the user's own window/Space switching moves it off the stage).

## Decision
1. We never change the user's Stage Manager or other system settings.
2. Each step first checks reachability. Reachable → act in the background (no focus change).
3. Not reachable → "bring forward": activate the app briefly, return focus to the user's app, then act from behind. The overlay says so ("Bringing Notes forward for a moment"), and it counts as a focus change in logs and benchmarks. Typing is held back while the app is in front, so the user's keystrokes never land in the wrong app.
4. Onboarding tells users that background mode works best with Stage Manager off, as a tip, not a requirement.
5. Off-Space / full-screen / minimised windows: tell the user, don't fail silently (finding 2).

## Consequences
- Background mode is "best effort, honest about it": the self-test and benchmarks report how many steps needed a bring-forward.
- Measured (spike part 3): bring-forward round trip ~210 ms; the app stayed reachable for 30 s+ afterwards. Reachability can still flip with the user's own Space/stage switching, so it's checked per step, right before acting.

## Electron editors (related)
The live Cursor test was skipped: it's the user's working app and the auto-mode guard blocked it. A stand-in (Antigravity) opened to a first-run screen. Finding 14 already shows Electron editors don't expose their text via AX, so we can't verify edits there by read-back; those apps use the vision path for verification. A live Electron press/set test moves to a later spike on a throwaway Electron app.

## Update 2026-12-17: strip windows still expose AX windows (human batch A, macOS 27.2)
With Stage Manager on and FixtureApp parked in the strip, `hc observe --app FixtureApp` said `reach ok`, walked the window and exited 0, so F052's bring-check saw nothing to bring forward. Evidence: AX (and AppleScript) report one normal window at (51,207) 900×732; `CGWindowListCopyWindowInfo(.optionOnScreenOnly)` lists one layer-0, on-screen, alpha-1 window at (−177,238) 95×115 (the strip thumbnail, partly off the left edge); `.optionAll` adds off-screen 64×64 and 1800×39 helpers. On stage the on-screen CG bounds equal the AX frame. So finding 2's "zero AX windows in the strip" no longer always holds, and "an on-screen layer-0 window" is not enough.

Rule (`Reach.onStage`, `app/Sources/HCReach/StageMatch.swift`): with Stage Manager on **or unknown**, `ok` also needs an on-screen layer-0 window whose overlap with one of the app's AX window frames is ≥ 50% of that frame and ≥ 50% of the CG window. The AX frames come from the per-window state read that already exists (150 ms per element, 300 ms budget), done once per check; no extra CG list call. No readable frame means no evidence: on → `off_stage`, unknown → `off_space`. Stage Manager off keeps the old fast path with no AX state read. Minimized / fullscreen / another Space are unchanged.

## Update 2026-12-17: window-server stage evidence (F179, ADR 0031)
The AX-overlap rule above trusts the target app's own AX frames, and a hostile app in the strip can report a frame equal to its thumbnail. F179 adds a window-server-only rule in front of it (`Reach.stageEvidence`, app/Sources/HCReach/StageEvidence.swift): `ok` needs an on-screen layer-0 window with alpha ≥ 0.5, at least half on one display, and not strip-shaped (≤ 240 × 240 and wholly inside a 240 pt band at the display's left or right edge), whatever the Stage Manager preference says (any app can write it). The AX-overlap rule still runs, against evidence windows only, and refuses strip-to-stage animation frames. `Reach.reachableNow` (F052) uses the same function. ADR 0031 has the reasoning, the measurements and the residual risks.

## Update 2026-12-18: point 3 amended by the human (R1, F053, ADR 0037)
Human decision (2026-12-18, recorded in F053's features.json notes): **keep the target on stage until the task
ends; give home back at turn end and on every stop path.** With Stage Manager on, giving focus back at once parks
the target in the strip, and since F179 it then reads `off_stage`, so "act from behind" can't work there. So
point 3 now reads: not reachable -> a gated, disclosed bring-forward; the app stays in front while the task acts
on it; the user's app comes back at the turn's end, or at once if the bring-forward fails or anything stops.
The disclosure says the user's typing goes to the app and that touching the keyboard or mouse stops the task
(ADR 0037 decision 9). Points 1, 2, 4 and 5 are unchanged.
