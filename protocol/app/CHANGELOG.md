# App channel changelog (menu-bar app ↔ brain)

Separate from the brain ↔ client protocol (`protocol/CHANGELOG.md`). Lockstep: the app and the brain ship in one
bundle, so a version mismatch is refused (the brain ends the tree with `ended{error}`).

## 1.0 (F101, ADR 0032)
- app → brain: `task{text, app}`, `stop{}`, `bye{}`. brain → app: `state{seq, phase, mode, agent, app}`,
  `ended{reason}`. No live, arm or consent field.
- Fixtures: `fixtures/valid/*.json` (canonical: sorted keys, no spaces, trailing newline) and
  `fixtures/invalid/*.json` (each rejected by both codecs; `duplicate_key.json` is only checked by the codecs,
  because a JSON Schema validator sees the parsed object).

## 1.1 (F180, ADR 0036)
- app → brain: `task` gains a required `id` (`tsk_` + 16–32 alphanumerics, minted by the app from the system
  random generator). Lockstep: both sides ship together, so the wire `v` stays `1`.
- brain → app: `progress{task, agent, app, step, verb, kind, label|null}` (one per planned or denied step; `label`
  is the target's own label, at most 80 Unicode scalars, or null when withheld) and
  `result{task, agent, outcome, reason|null, planned, denied}` (exactly one per accepted task).
- No free-text summary and no typed text anywhere: the app renders fixed templates (ADR 0036). Still no live, arm
  or consent field.
