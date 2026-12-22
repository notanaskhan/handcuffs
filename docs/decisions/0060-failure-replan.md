# 0060 — Failure handling: a step that didn't land re-plans from a fresh look, at most twice per step; plan_stale between lines on structural change

**Status:** accepted for the build (F067, 2026-12-21). Contract docs/sprints/F067.md, Rev 2 approved by the
evaluator. Numbered 0057 on the branch; renumbered 0060 at the merge with main (F106 took 0057, F120
0058, F063 0059; 0061 is any-app).

## Context

Until F067 a step whose result wasn't `verified` ended the run with exit 11 (F049), except a `stale` step,
which re-planned (F050, ADR 0038). F061 (ADR 0047) built the outcome model and a fixed failure note but didn't
wire it. F066 (ADR 0054) streams lines and handed two things here: calling `plan_stale` between queued lines
(REQUIRED note) and keeping a provider refusal terminal (security L2).

## Decisions

1. **One closed table** (`step_end.verdict_for`) sorts a step's result. Keyed on the wire status and reason;
   a wire `verified` goes on only when `classify` agrees (or it is a posted key). `failed` (any reason),
   `unverifiable`, and `refused` with `expired`/`busy` re-plan. `stale` keeps F050's path, `unreachable`
   exit 4. Every other refusal (`not_armed`, `bad_ticket`, `secure_field`, `focus_changed`, `wrong_app`,
   `replayed`, `private_mode`, `replaced`, `stopped`), `no_answer`, an unbound or inconsistent `verified` and
   anything unmatched end the run (exit 11). `focus_changed`/`wrong_app` are the user taking over: re-planning
   would fight them. `no_answer` may still be in flight. Gate outcomes (nothing sent) let the turn go on.
2. **No retry is ever automatic.** A re-plan drops the rest of the turn (queued and still-streaming lines),
   ends the turn (`end_turn`), observes afresh and asks the planner again with one fixed note: F061's
   `failure_note`, a new `declined_note`, or F050's note. Whatever it plans goes through `Session.submit`, the
   step check, the full gate and a new card. ADR 0047 § 2 holds trivially.
3. **Declined cards** (`no`, timeout, other input) drop the rest of the turn; reason `other` (couldn't confirm
   safely) still ends the run. **Security review fix (MEDIUM + LOW, 2026-12-21):** a declined card of a
   one-tap consequential class (`always_confirm.*`: send, spend, delete incl. unplaced keys, quit, grant; and
   every `name_floor.*` id; fails closed) and **any** timed-out card pause the run at once (the paused line
   and record, exit 11): no re-plan, so no second card for the same thing in that run. Before the fix a
   verified step (an injected "press Escape") reset the per-step count and the same Send was re-asked up to
   the 10-turn cap. Only a declined risk-only card re-plans (`declined_note`), and the run's decline count is
   sticky (verified progress never resets it): the third decline pauses. *Why pause, not "refuse the
   matching re-planned action" (same verb + intent class + target fingerprint):* pausing needs no match key
   an injected plan could dodge (another Send button, Return in the field, a shortcut) and no new gate rule;
   it is both simpler and stronger. The cost (the planner can't route round a refused Send in the same run)
   is intended; F068's ask/resume and F189's never-ask-twice build on it.
4. **Cap.** At most 2 re-plans per step (`Progress.fail`: "one step" = the run's verified count hasn't grown);
   the third time the run prints a fixed `paused` line and record and exits 11. `hc run` has no answer
   channel, so the ask/resume is F068's (note added to F068). Interim bound: 10 planner turns per run (F068's
   max-steps cap replaces it). F050's stale cap is unchanged.
5. **A provider refusal stays terminal.** It is never re-planned; a refusal that ended the stream while a
   failing line's act was in flight wins over that line's re-plan (`feed.end` is checked after the loop).
6. **plan_stale between lines.** In armed Live, for an act step after the turn's first sent step, or after a
   wait (an `ask`, a `wait`, a card, including the re-check after a Yes), the step check's fresh observation
   is compared with the turn's. Only a **structural** change asks: the window title or the net row count
   changed. ADR 0008 puts non-editable content, the label and the frame bucket into the fingerprint, so value,
   label and position edits are balanced remove/add pairs and are reported only as `rows_changed`. The check
   (heuristic, then the routed decisions model, else the default `stale`) can only refuse
   (`deny.plan_stale`, before the gate) and re-plan.

## Consequences

- **Deviation from plan.md § 5.1 step 6** ("`unverifiable` → vision check or ask"): `unverifiable` re-plans
  and the planner decides from a fresh look (ADR 0047 § 2). Vision (F079) can slot in before the re-plan.
- **Cost offline.** A structural change after an act costs one extra planner turn. Known: "put Name, tap Add,
  put Name, tap Add" re-plans after the first Add if it inserts a row; a busy app with a live list re-plans
  often (bounded by the turn cap). A truncated walk (400 rows) may hide a net change; the exact target check
  still guards the act.
- **Data.** The plan_stale.v1 question sends the next action's summary and target label then and now, counts
  and flags: never a value or a window title. That stays inside ADR 0018's disclosed risk.v1 fields.
  Model-exempt actions (secure, Private mode, put, keys) never reach the model.
- **Risks named.** An absent user faces at most one 30 s timed-out card per run (a timeout pauses). Posted keys count as
  verified and reset the per-step count (bounded by the turn cap). F189's carry-over rows for
  `focus_changed`/`unreachable` need F068's resume, since F067 keeps them terminal. `deny.focus_moved` keeps
  its F179 line ("Re-planning from a fresh look") but still ends the run: backlog LOW for F068.

## Addendum (F193, 2026-12-22)
- A launch whose result is a re-plannable row (`failed`, `unverifiable`, `refused` `expired`/`busy`) re-plans
  with why `not_opened` and the fixed note `<bundle id> did not open (<status>[: <reason>]); still in <current
  bundle id>`: two pattern-checked bundle ids and closed enums, no app name. Every terminal row stays terminal.
- `Progress.fail()` keys "one step" on `Progress.work` (verified non-launch input acts; in Rehearsal planned
  ones), so a verified launch in between never resets a step's failure count.
- The bounce pause (F193 D4a) is a new closed why `switching` on the `paused` record; it is never re-planned.
- A planner turn that moved the task is not a re-plan: `MAX_PLANNER_TURNS` counts `turns - moves`.
