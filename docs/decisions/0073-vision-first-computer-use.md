# 0073 — Hybrid, vision-first computer use

Status: accepted (human, 2026-12-23). Supersedes the AX-first acting model of ADRs 0024, 0033, 0062, 0066, 0071 and 0072 where they conflict; those mechanisms stay as helpers or behind a flag until the live suite shows the new path beats them.

## Context

Twenty-two live bugs on 2026-12-22/23 (docs/progress.md) share a few causes:

- **AX-first foundation.** We acted mainly through the accessibility tree (AX press, a 5-rung click ladder, `set`, element tables) with special cases per app kind (Chrome's code-sign clone, Electron, web tiles, sidebar rows, focus moves, several windows). Web pages, where most real tasks happen, are where AX is weakest: tiles can't be pressed and trees are huge and truncated (the 400-row cap, the 37-step YouTube loop).
- **Offline-only verification.** ~17,500 Python and ~2,300 Swift tests ran against fakes that encoded the same wrong assumptions. Green offline said little about real apps.
- **Refuse-first safety** loosened one bug at a time; nine of the 22 bugs were the agent blocking itself.
- **Narrow fixes** and **dev-environment** failures (version mismatches, permissions credited to the launching terminal, machine overload, iCloud).

## Decision

1. **Primary path: pixels + real input.** The agent looks at screenshots and acts with the real pointer and keyboard through the Claude API computer use toolset, as the current docs specify (the human reports `computer_toolset_20260801`, no beta header, with Sonnet 5.6 supported; we follow the docs as read). The client implements the toolset's actions as real input (screenshot, zoom, clicks incl. right/middle/double/triple, drag, move, mouse down/up, scroll, type, key, hold key, wait) with exact screenshot↔screen coordinate mapping on every display and scale.
2. **Our extra actions:** `paste` (clipboard, saving and restoring the user's clipboard; default for multi-character text in browsers, Electron and rich editors), `launch`, `spotlight`, `open_url`, `space_left` / `space_right`.
3. **Accessibility is a helper, never a gate.** Each screenshot carries compact AX context (front app, window title, URL, focused element, a short list of visible labelled controls). An AX hit-test at every click point names what is about to be clicked for the safety gate and the step label. AX actions stay only as an accelerator where clearly reliable (native text fields, menus) and for background jobs that don't need the screen; any AX failure falls back to the pixel path. The old AX-heavy paths go behind a flag and are deleted once the live suite shows the new path beats them.
4. **Screen ownership.** While Atlas works it owns the screen and pointer and yields instantly when the user touches the mouse or keyboard; it resumes when the user is idle and waits for a ~0.5 s typing pause before switching apps.
5. **Privacy.** Screenshots go to the configured provider (Anthropic by default) after Screen Recording onboarding and a plain disclosure. Hard exclusions: handcuffs' own windows, Private mode and password managers are never captured.
6. **Provider interface.** A small computer-use provider interface keeps OpenAI, Google or a local model possible later; the README says honestly that v1 is Anthropic-first.
7. **Safety from one table.** docs/policy.md is the single allow/ask/deny table; the gate is implemented from it and tested as a matrix. On-screen text is data, never instructions; the agent always stops at the payment step.
8. **Live verification gates merges.** A live scenario suite runs the real app in a macOS VM reset to a clean snapshot per run (typed tasks), with checkable end states and a capability ladder (a level is done at ≥ 9/10 per scenario). 3× smoke runs after each merge, 10× to sign off a level; merges need lint + offline tests green and no live regressions. Budget: ≤ $25 per sign-off run, ≤ $100 per week; spend is reported every session.

## Consequences

- The brain's main loop changes from our line grammar (parser → gate per line) to a tool-use loop over computer-use actions; the gate judges each action with its hit-test facts.
- Reused: the safety gate, HeldLedger and the client's key/pointer posting, ScreenCaptureKit capture (F074), the cursor overlay and Graphite UI, voice, app launch and window repair, the steps log.
- Background acting (AX) remains only for jobs that don't need the screen.
- The design note (docs/design/vision-first.md) records how the pieces fit and what goes behind the flag.
