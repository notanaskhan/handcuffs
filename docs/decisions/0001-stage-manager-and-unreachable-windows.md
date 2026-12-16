# 0001 — Stage Manager and windows the agent can't reach

Date: 2026-12-16 · Status: accepted (spike-level; planner may refine)

## Context
Spike part 2 (`docs/spikes/background.md`, finding 12): with Stage Manager on, windows that are not on the current stage expose no AX windows, so the agent can neither read nor act on them. An app becomes reachable after it has been frontmost once, and stays reachable behind the frontmost app for a while (only the few most recently used apps).

## Decision
1. We never change the user's Stage Manager or other system settings.
2. Each step first checks reachability. Reachable → act in the background (no focus change).
3. Not reachable → "bring forward": activate the app briefly, return focus to the user's app, then act from behind. The overlay says so ("Bringing Notes forward for a moment"), and it counts as a focus change in logs and benchmarks. Typing is held back while the app is in front, so the user's keystrokes never land in the wrong app.
4. Onboarding tells users that background mode works best with Stage Manager off, as a tip, not a requirement.
5. Off-Space / full-screen / minimised windows: tell the user, don't fail silently (finding 2).

## Consequences
- Background mode is "best effort, honest about it": the self-test and benchmarks report how many steps needed a bring-forward.
- Still to measure: how long a bring-forward takes and how long the app stays reachable afterwards.

## Electron editors (related)
The live Cursor test was skipped: it's the user's working app and the auto-mode guard blocked it. A stand-in (Antigravity) opened to a first-run screen. Finding 14 already shows Electron editors don't expose their text via AX, so we can't verify edits there by read-back; those apps use the vision path for verification. A live Electron press/set test moves to a later spike on a throwaway Electron app.
