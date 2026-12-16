# Progress log

Newest entries at the bottom. Each session appends: date, feature worked on, what changed, evaluator verdict, what's next, anything blocked or needing the human.

---
## 2026-12-16 — Direction set (pre-Stage 0)
- Kit moved to repo root, git initialised.
- Product direction decided with the human and written into `docs/project-brief.md`: one fast, named agent (speed first), multi-agent-ready data model with multi-agent opt-in/experimental later, any model per job (default: cloud planner, local STT + decisions), honest benchmarks/self-test/cost disclosure, design direction "playful agents, serious controls" (character = cursor, permission labels).
- Freefall: reference only, copy no code or product surface. Reviewed its history to 2026-12-16 (v0.2.0; already has saved-task replay and opt-in local models, single acting turn per session).
- Added Stage −1 (background-mode spike) to `docs/workflow.md`.
- Next: run the spike → `docs/spikes/background.md`, then Stage 0 with the planner.

## 2026-12-16 — Spike part 1: read-only background probe
- Granted Accessibility to Cursor (Full Disk Access is not needed; the human can revoke it).
- Ran `spikes/background/probe_read.swift` + `probe_enable.swift` on WhatsApp, Granola, Cursor. Results in `docs/spikes/background.md`.
- Key findings: only current-Space windows are reachable; reading never steals focus; Electron apps need `AXManualAccessibility` (Cursor 24→500 elements) and some (Granola) stay opaque → need a vision fallback.
- Next: spike part 2 — live AXPress / AXValue on throwaway docs (Notes, Safari, Finder, Mail draft, one Electron app) with the human present.
