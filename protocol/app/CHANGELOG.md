# App channel changelog (menu-bar app ↔ brain)

Separate from the brain ↔ client protocol (`protocol/CHANGELOG.md`). Lockstep: the app and the brain ship in one
bundle, so a version mismatch is refused (the brain ends the tree with `ended{error}`).

## 1.0 (F101, ADR 0032)
- app → brain: `task{text, app}`, `stop{}`, `bye{}`. brain → app: `state{seq, phase, mode, agent, app}`,
  `ended{reason}`. No live, arm or consent field.
- Fixtures: `fixtures/valid/*.json` (canonical: sorted keys, no spaces, trailing newline) and
  `fixtures/invalid/*.json` (each rejected by both codecs; `duplicate_key.json` is only checked by the codecs,
  because a JSON Schema validator sees the parsed object).
