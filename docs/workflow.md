# Build workflow

Our harness combines the patterns that hold up in practice:
- **Spec-driven development** (GitHub Spec Kit style): spec → plan → tasks before code.
- **Anthropic's long-running harness**: initializer session, `features.json` as the definition of done, one feature per session, progress log + git as memory.
- **Anthropic's planner / generator / evaluator**: a separate, skeptical evaluator that exercises the real software and fails anything below the bar, with a sprint contract agreed up front.
- **OpenAI's harness engineering**: short map-style CLAUDE.md, docs as the system of record, rules enforced by linters and tests (with fix-it messages), periodic cleanup, and "when the agent fails, add the missing tool/doc/guardrail".

Roles: the main Claude Code session is the **generator**. `planner`, `evaluator` and `security-reviewer` are subagents in `.claude/agents/`.

---

## Stage −1 — Spike (once, before the spec is final)
Test the riskiest assumption with throwaway code in `spikes/`: can one agent act reliably in the background across common real apps? Record measurements in `docs/spikes/background.md`. Read-only first; any live action only on throwaway targets the agent created itself and marked `handcuffs-spike`, with automatic cleanup afterwards (approved 2026-12-16; previously required me present). Spike code is never promoted to production code as-is.

## Stage 0 — Initializer (once)
1. Use the `planner` subagent to turn `docs/project-brief.md` + the spike results into:
   - `docs/spec.md` — user-facing behavior, non-goals, safety requirements, success metrics.
   - `docs/plan.md` — architecture, module boundaries, protocol, phase plan, test strategy, risks.
   - `docs/features.json` — 40–150 small, independently testable features, all `passes: false`.
2. I review and approve spec + plan before any implementation.
3. Create the skeleton: repo layout, `Makefile`, `init.sh` (installs pinned deps, runs tests), lint + type check + test CI, empty `docs/progress.md`, `docs/decisions/`.
4. Commit: "initializer: spec, plan, features, skeleton".

## Stage 1 — Sprint loop (every feature)
1. **Orient**: read `progress.md`, git log, `features.json`; run tests.
2. **Pick** one failing feature.
3. **Sprint contract**: write `docs/sprints/<feature-id>.md` — what will be built, files touched, how it will be verified (exact tests, commands, expected outputs, measured numbers). Ask the `evaluator` subagent to review the contract; revise until it agrees the checks would prove the feature works.
4. **Build test-first**: failing test → implementation → green. Small commits.
5. **Self-check**: full test suite, lint, types (`make lint test`) after every change. Nothing red. The full local suite must stay under 2 minutes. Don't wait for CI between features; push after each completed feature (CI layout and speedrun pause: ADR 0002).
6. **Evaluate**: hand the `evaluator` the contract and the diff. It runs the checks itself, tries to break the feature, and returns PASS or FAIL with reasons. FAIL → fix and re-evaluate. Never argue an evaluator FAIL away; fix it or escalate to me.
7. **Security review** (required if the change touches input posting, capture, permissions, the safety gate, model I/O, network, secrets, MCP, or file writes): `security-reviewer` subagent. Any HIGH finding blocks.
8. **Close**: set `passes: true` + `evidence` in `features.json`, append to `progress.md`, commit.

## Stage 2 — Every ~10 features: gardening
- Run the `evaluator` on the whole app end-to-end against the spec, not just the last feature.
- Remove dead code, update stale docs, tighten lint rules for any mistake that happened twice (rule message must say how to fix it).
- Re-run benchmarks; record latency p50/p95 and success rate in `docs/benchmarks.md`.

## Quality bars (the evaluator grades on these; any below bar = FAIL)
| Criterion | Bar |
|---|---|
| Functionality | Contract checks all pass when the evaluator runs them, plus its own edge cases |
| Safety | Dry-run default holds; every action path goes through the gate; kill switch works; risky actions ask |
| Tests | New behavior has tests; tests are offline and deterministic; no skipped/xfail added silently |
| Code quality | Small cohesive modules, clear names, no duplication, no TODO stubs presented as done |
| Performance | No regression > 10% on benchmark p50 without an ADR explaining why |
| Docs | Spec/plan/ADRs updated if behavior or design changed |

## What "real" verification means here
This is a macOS desktop agent, so browser automation isn't the main check. The evaluator uses:
- the offline test suite with fake model / fake decider / fake app;
- the CLI in dry-run against a **fixture app** (a tiny SwiftUI app in the repo with known buttons/fields) and asserts the planned events;
- recorded timing logs for latency claims;
- on a real Mac only when I'm present: live mode against the fixture app, never against my real apps.

## Escalate to me (stop and ask) when
- a change would weaken a safety rule, permission, or the dry-run default;
- the spec is ambiguous or the evaluator and you disagree twice;
- a dependency needs to be added or upgraded;
- anything would touch files outside this repo, push, publish, or spend money.

## Launch speed mode (human decision 2026-12-21, revised the same day: "somewhat quicker, not as lenient")
Until the public preview ships:
- **Risky features** (anything that posts input, changes the gate or permissions, or replays: undo, turn loop, Live in the app, replay, smooth mode, signing):
  - one contract review round (evaluator), not several;
  - a full evaluator pass at the end, with mutants on the safety code;
  - a security review of the finished code;
  - HIGH and MEDIUM findings block; LOW findings go to docs/backlog.md.
- **Low-risk features** (installer/DMG, onboarding UI, README, demo kit, docs):
  - no contract review;
  - one light evaluator pass at the end;
  - no security review unless the feature touches permissions or input.
- **Always:** tests first (red committed first), tests offline, and the CLAUDE.md hard rules.
- **Before F178:** one whole-app security audit before the public launch.
- **Capacity:** up to 5 parallel builds; live checks in large batches.
