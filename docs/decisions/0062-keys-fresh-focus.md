# 0062 — Keys are judged on a fresh focus

**Status:** accepted (F194, 2026-12-21). Amends ADR 0056's bound "keys keep the one-keystroke-per-observation
rule; `focused()` … stays stale" and its rejected alternative "un-staling `focused()` after a step check", for
one keys action at a time. Contract: docs/sprints/F194.md (Rev 1).

## Context

Live, Chrome: `tap e8`, `put e8 "youtube.com" replace`, `keys return`. After the tap the resolver marked the
turn's focus stale (F030), so `focused()` was None. The Return was denied `deny.secure_field` (secure-unknown)
and counted as a send, although the step observation taken right before it showed the address bar focused
and holding "youtube.com". Nothing read that observation's focus.

## Decision

For one `keys` action whose focus is stale, the gate judges the focus of a fresh observation taken right
before it:

- **Which keys:** a plain Return/Enter (`search_return.plain_return`) or a chord holding cmd or ctrl whose one
  main key is not delete, forward-delete or space (`fresh_focus.rebinds`). Printable characters, space,
  delete, backspace and forward-delete stay judged with an unknown focus (one keystroke per observation,
  F030). They never look again.
- **Which observation:** armed Live: the step check's own (F050/F051), after F067's `plan_stale` and the stop
  re-check. Rehearsal and unarmed Live: one read-only step observe through the run's observer; no answer
  leaves the focus unknown (never a new refusal) and ends such looks for the turn.
- **Which focus (`fresh_focus.pick`):** the turn's app and process, reachable, newer; exactly one focused
  element; its fingerprint unique in the body and matching exactly one shown row; both looks agreeing on
  role, subrole, in_web and container (`resolver.merge_looks`). Label, value and near come from the fresh
  look; default button, modal and secure are combined fail-closed. Anything else is unknown, as today.
- **Who reads it:** every gate stage, through `ShownResolver.focused()`, for that action only (keyed by agent
  and action id; `after()`, `load()`, `clear()` and the next `before_step` end it). The ticket's `focus_fp` is
  the fresh fingerprint (`keys_focus`); the client re-checks it by fingerprint in its own walk.
- **Cards:** the WaitBarrier remembers the held decision with the fresh focus (`judged_for`), so the card's
  re-check compares with what the gate judged. The confirmed path never re-binds: its ticket is the first
  decision's act body.
- **Never the put's target:** nothing reads `put_focus`, an earlier action's target or the put's text (not
  F186 R2-9's adoption).

## Why this is not ADR 0056's rejected alternative

0056 rejected un-staling `focused()` because keys would act on a fresh but **unjudged** focus. Here the fresh
focus is judged by every stage, for one action, with its own observation, and the client re-checks it.
Typing keys keep the old rule, so no run of keystrokes is judged on one observation.

## Bounds and follow-ups

- Multi-agent (F122+): `focused()` takes no agent; the re-bind is set only for the session's own agent and
  cleared on every `before_step` entry. A session with several agents must key `focused()` by agent.
- `omnibox_pins.PINS` is still empty (ADR 0052): until the B1 probe pins Chrome's address bar, a Return there
  is a send (judged on the right focus now, but not navigation).
- The F069 cursor keeps the turn's focused frame for a re-bound keys action (cosmetic).
- `merge_looks` reads subrole and in_web in `resolver.py` (plumbing) only to require both looks to agree; it
  never qualifies a Return (that stays `search_return.search_kind`).

## Tests

`tests/unit/session/test_fresh_focus.py`, `test_keys_rebind.py`, `test_keys_fresh_focus_live.py`,
`test_keys_fresh_focus_rehearsal.py`, `tests/guardrails/test_keys_fresh_focus_static.py`.
