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

## 1.2 (F102, ADR 0043)
- **First merge wins.** F102 claims 1.2; F109 (parked) also claims it and F153 / F185 may add messages. Whichever
  merges first keeps 1.2; each later one renumbers to the next minor at rebase (CHANGELOG and header only, never a
  schema redesign). Lockstep: the wire `v` stays `1`.
- app → brain: `listen{id, op, app}`: `id` is an utterance id minted by the app (`utt_` + 16–32 alphanumerics),
  `op` ∈ `start | end | cancel`, `app` is the target bundle id on `start` and `null` otherwise.
- brain → app: `mic{id, state, reason}`: the client's `listen_status` for that id (same states; `listening`,
  `finishing` and `max_duration` are not terminal), plus the brain's own refusals (`stt_not_on_device`,
  `routing_unavailable`, `no_client_voice`); a reason iff `refused`.
- brain → app: `heard{id, final, text}`: partials, then exactly one final per id (empty text when nothing was
  said). **This reverses 1.1's "no free text" rule for this one message:** the text is the user's own transcript,
  untrusted, sanitised on display, cleaned again before it can become a `task`, and never logged on either side.
  No other brain → app message carries free text.
- Still no live, arm, consent or confirm field anywhere.

## 1.3 (F153, ADR 0053)
- **First merge wins** with F185 (which also claims 1.3) and F109: a later one renumbers at rebase (CHANGELOG and header only). Lockstep: the wire `v` stays `1`.
- brain → app: `confirm_show{card, task, action_id, decision_id, tier, limit_ms, action, why[≤4], more_why, launch, agent{id, name}, app{bundle_id, name}, target, text, lines, chars, waiting}`. `card` is `cnf_` + 20 alphanumerics, fresh per card. Trusted fields come from brain code only (the action line, the WHY table, the gate's own launch id, ids, counts, `limit_ms` from the constants: 30000 must / 3000 heads-up). **This widens the free-text exception:** `agent.name`, `app.name`, `target` (screen text) and `text` (what would be typed) are untrusted, escaped by the brain with the terminal card's escaping (only printable characters, plus `\n` in `text`), refused by the app if any control, format, bidi, separator, private-use or unassigned character is left, display-only, never logged or persisted on either side.
- brain → app: `confirm_close{card, reason}` (`approved | now | expiry | declined | timeout | cancelled | stopped | replaced`), display only; `stopped` hides every card.
- app → brain: `confirm_view{card, shown | hidden}` and `confirm_reply{card, action_id, decision_id, answer}` (`yes | no | now | cancel | expired`). A reply only ever reaches the brain's ConfirmQueue judge; it is the only app → brain message that can lead to an act.
- `result.reason` gains `declined` and `confirm_timeout`, valid only with `outcome: cancelled`.
- Still no live, arm or consent field anywhere.
