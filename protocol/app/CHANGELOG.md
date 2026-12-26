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

## 1.4 (F153, ADR 0053)
- Renumbered from 1.3 at the merge after F185 (first merge wins: F185 kept 1.3; CHANGELOG and header only). F109 renumbers again if it lands. Lockstep: the wire `v` stays `1`.
- `confirm_close` reason `replaced`: the card's task was replaced (F185); the card is cancelled, never approved.
- brain → app: `confirm_show{card, task, action_id, decision_id, tier, limit_ms, action, why[≤4], more_why, launch, agent{id, name}, app{bundle_id, name}, target, text, lines, chars, waiting}`. `card` is `cnf_` + 20 alphanumerics, fresh per card. Trusted fields come from brain code only (the action line, the WHY table, the gate's own launch id, ids, counts, `limit_ms` from the constants: 30000 must / 3000 heads-up). **This widens the free-text exception:** `agent.name`, `app.name`, `target` (screen text) and `text` (what would be typed) are untrusted, escaped by the brain with the terminal card's escaping (only printable characters, plus `\n` in `text`), refused by the app if any control, format, bidi, separator, private-use or unassigned character is left, display-only, never logged or persisted on either side.
- brain → app: `confirm_close{card, reason}` (`approved | now | expiry | declined | timeout | cancelled | stopped | replaced`), display only; `stopped` hides every card.
- app → brain: `confirm_view{card, shown | hidden}` and `confirm_reply{card, action_id, decision_id, answer}` (`yes | no | now | cancel | expired`). A reply only ever reaches the brain's ConfirmQueue judge; it is the only app → brain message that can lead to an act.
- `result.reason` gains `declined` and `confirm_timeout`, valid only with `outcome: cancelled`.
- Still no live, arm or consent field anywhere.

## 1.5 (F120, ADR 0058)
- Brain → app only. Lockstep: the wire `v` stays `1`. Still no live, arm or consent field app → brain: Live comes only
  from the spawn (`HC_APP_LIVE=1` in a fresh tree's environment, set by the app from the switch's gated click).
- `state.live_block` (optional, on the wire only when set; `null` is invalid): `stop_gesture | not_trusted |
  unavailable`. A Rehearsal tree reports its tap mirror (Input Monitoring off, or the tap turned off); a Live tree
  whose arm was refused reports why, once, before `ended{live_refused}`.
- `ended.reason` gains `live_refused`.
- `progress.kind` gains `acting` (a Live act was written to the client) and `asking` (a Live decision waits for the
  user's answer).
- Fixtures: valid `state_live_block`, `state_live`, `ended_live_refused`, `progress_acting`, `progress_asking`;
  invalid `state_live_block_bad`, `state_live_block_null`, `ended_reason_live`.

## 1.6 (F188, ADR 0055 § 3)
- Brain → app only. Lockstep: the wire `v` stays `1`.
- `state.labels{sends, spends}`: the Sends and Spends labels the session's gate uses, both exact bools. The brain
  always sends it; the app's decoder accepts it absent (a 1.5 brain) and refuses `null`, a missing key, another
  key or a non-bool. The menu shows "Sends: on (asks once) · Spends: on (asks once)" (fixed text) once known.
- Fixtures: valid `state_labels`; invalid `state_labels_missing_spends`, `state_labels_extra_key`,
  `state_labels_not_bool`, `state_labels_null`.

## 1.7 (chrome-task, ADR 0036 update)
- Brain → app only. Lockstep: the wire `v` stays `1`.
- `result.question` (optional; on the wire only with `outcome` `cancelled` and `reason` `needs_answer`; `null` is
  invalid): the planner's `ask` text when the task paused for an answer the tree can't take, so the bar can show
  "<agent> asks: “…” — type your answer as a new task." 1–200 Unicode scalars, the `field` pattern (no control or
  format character). The brain escapes and caps it (hc.core.printable); the app sanitises it again on display and
  never logs it. It is the only model text in a result.
- `result.reason` gains `launch_failed` (a launch the client failed: the app didn't open) and `steps_failed`
  (every step that didn't happen failed in the app; none was denied by the gate). `all_denied` stays for gate
  denials. `result.app_name` (optional, only with `failed` / `launch_failed`, 1–80 scalars, `field` pattern): the
  launched app's catalog name, so the bar says "I couldn't open Google Chrome."
- Fixtures: valid `result_needs_answer_question`, `result_launch_failed_app`, `result_steps_failed`; invalid
  `result_app_name_wrong_reason`, `result_question_wrong_reason`, `result_question_too_long`,
  `result_question_control`, `result_question_empty`, `result_question_null`.

## 1.9 (reach-any, ADR 0070)
- Brain → app only. Lockstep: the wire `v` stays `1`.
- `result.reason` gains `no_window` (with `outcome` `failed`): the task's app never showed a window on this
  screen, even after the bring-forward asked it to reopen and waited, so the bar says "Granola didn't open a
  window." instead of the generic `unreachable` line.
- Fixtures: valid `result_failed_no_window`.

## 1.10 (interact, human 2026-12-22)
- Brain → app only. Lockstep: the wire `v` stays `1`.
- `result.reason` gains `reply_cut_off` (the planner's reply stopped part way: provider error, output limit, an
  inconsistent stream or a provider refusal) and `reply_unreadable` (its lines didn't parse or were prose, and
  nothing ran from them), both with `outcome` `failed`. A discarded turn that is neither is now `gave_up`, never
  `planner_failed` ("the model didn't answer properly" was shown for step refusals). The app adds what last
  went through and what didn't from its own step lines, so an ending never says "Nothing was done." after a step
  went through.
- Fixtures: valid `result_reply_cut_off`, `result_reply_unreadable`.

## 1.11 (vision-p2, ADR 0076)
- Brain → app only. Lockstep: the wire `v` stays `1`.
- `progress.kind` gains `paused`: the computer-use loop yielded because the user is using the Mac (their own mouse
  or keyboard); nothing more is posted until they stop for 1.5 s, then it goes on from a fresh screenshot. The
  step is the next step's number, `verb` is `wait`, `label` is null. The app shows one fixed line
  ("Paused — you're using the Mac"); the next `acting` line replaces it.
- Fixtures: valid `progress_paused`.

## 1.12 (task-stream, human 2026-12-24)
- App → brain only. Lockstep: the wire `v` stays `1`; old lines are unchanged (the key is optional).
- `task` gains an optional `follows` (a task id, never `null`, never the task's own id): the user kept talking
  after the auto-send (hands-free, the same listening stretch: words within 3 s of the last command's final, no
  "Atlas" needed), so this speech continues the task the app saw running.
  - `follows` is the brain's current task: the text joins it (hc.session.follow_ups); the computer-use loop adds
    it at the next turn boundary as a user text block ("The user added: ..."), and the task doesn't end while
    some is queued. Nothing is cancelled or replaced. The id gets the same `result` as that task, sent just
    before it.
  - `follows` is the task waiting to start: its text is added to that task's; the id shares its result.
  - `follows` is the task that ended last, at most 10 s ago, and nothing runs: a new task whose text carries the
    previous task and its final sentence as context. Speech the running task never took (the line-grammar
    path, Rehearsal) starts the same way after it ends.
  - Otherwise: an ordinary `task`.
  - The app: the pending task stays pending; if its result comes before the follow-up's, the newest follow-up
    becomes pending (the brain started it as a new task).
- Follow-up text is the user's speech, checked like any task text; every action it leads to goes through the gate.
- Fixtures: valid `task_follows`; invalid `task_follows_null`, `task_follows_bad_id`.

## 1.13 (launch v0.1, 2026-12-24)
- brain → app: `result.answer`, optional, only with `done` / `partial`: the vision model's closing sentence (what
  it found or did), escaped and capped (400 Unicode scalars) by the brain. Untrusted model text: display only,
  never logged, never a command. The panel shows it in place of the generic Done line.

## 1.14 (voice barge-in, ADR 0083, 2026-12-24)
- brain → app: `mic.echo` (required, nullable): on `listening`, the client's microphone echo mode — `cancelled`
  (Apple voice processing takes the Mac's own sound out of the input) or `raw` (the plain mic); null on every
  other state. A second `listening` for the same id says the mode changed mid-utterance (voice processing fell
  back to the raw mic). Closed values, never text. The app lets speech through while Atlas talks (spoken
  barge-in) only while it is `cancelled`. Fixtures: valid `mic_listening_echo_{cancelled,raw}`, invalid
  `mic_echo_unknown`; every `mic` fixture carries `echo`.

## 1.15 (model roles / act on partial speech, ADR 0086, 2026-12-25)
- app → brain: `speaking{on}` (exact bool): Atlas's own voice (a spoken answer or a card's question) started
  (`true`) or ended (`false`, also when cut off by the user's voice or a press). The brain runs no early opening
  step (act on partial speech) while Atlas talks or within 1.5 s after, so its own words or the room can't open
  anything. Closed value, never text. Fixtures: valid `speaking_on`, `speaking_off`; invalid
  `speaking_not_bool`, `speaking_extra_key`.

## 1.16 (cloud speech, ADR 0088, 2026-12-25)
- brain → app: `mic.speech` (optional; absent or null means on this Mac): on `listening` only, `cloud` when this
  utterance's audio also goes to the cloud speech provider (Deepgram, zero retention), `on_device` otherwise.
  Closed values, never text. The app shows the cloud disclosure while it is `cloud`. Fixtures: valid
  `mic_listening_speech_cloud`; invalid `mic_speech_unknown`.

## 1.17 (fix-actions, 2026-12-26)
- brain → app: `progress.verb` gains `file` (a `files` tool step, ADR 0079) and `integration` (a calendar /
  reminders / contacts step, ADR 0085). Before this the brain's progress feed had no app verb for them and
  counted every such step `internal`, so a task whose file steps all went through ended "Could not do it:
  something went wrong inside handcuffs". The label stays null for both (file names are the user's data).
  Fixtures: valid `progress_file`, `progress_integration`.
