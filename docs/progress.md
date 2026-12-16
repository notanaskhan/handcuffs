# Progress log

Newest entries at the bottom. Each session appends: date, feature worked on, what changed, evaluator verdict, what's next, anything blocked or needing the human.

---
## 2026-12-16 — Direction set (pre-Stage 0)
- Kit moved to repo root, git initialised.
- Product direction decided with the human and written into `docs/project-brief.md`: one fast, named agent (speed first), multi-agent-ready data model with multi-agent opt-in/experimental later, any model per job (default: cloud planner, local STT + decisions), honest benchmarks/self-test/cost disclosure, design direction "playful agents, serious controls" (character = cursor, permission labels).
- Freefall: reference only, copy no code or product surface. Reviewed its history to 2026-12-16 (v0.2.0; already has saved-task replay and opt-in local models, single acting turn per session).
- Added Stage −1 (background-mode spike) to `docs/workflow.md`.
- Next: run the spike → `docs/spikes/background.md`, then Stage 0 with the planner.
