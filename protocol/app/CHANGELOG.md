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

## 1.3 (F185, ADR 0051)
- **First merge wins.** F185 claims 1.3; F153 and F109 (parked) may claim it too. Whichever merges first keeps 1.3;
  each later one renumbers to the next minor at rebase (CHANGELOG and header only). Lockstep: the wire `v` stays `1`.
- brain → app: `result.reason` gains `replaced`, valid only with `outcome: "stopped"` (schema `if/then`; both codecs
  refuse it with any other outcome). It is the one result of a task a newer `task` replaced (L18: a task cancel,
  not the global stop).
- app → brain: no change on the wire; a `task` may now be sent while the tree is `working` (it replaces the running
  task).
- Fixtures: valid `result_stopped_replaced`; invalid `result_done_replaced`, `result_failed_replaced`.
- Still no free text from the brain (other than F102's `heard`), and no live, arm, consent or confirm field.
