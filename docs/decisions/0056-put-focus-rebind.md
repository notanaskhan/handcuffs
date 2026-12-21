# 0056 — A put's focus is re-bound from its own step check

**Status:** accepted (fix-live-sitting3, 2026-12-20). Amends one sentence of ADR 0038 ("A pass adopts
nothing") for one case only. Its keys bound and rejected alternative 3 are amended by ADR 0062 (F194).

## Context

Batch B sitting 3: in "insert ' t' ten times", the second put of a turn was always `refused (focus_changed)`
(2/2); single puts verified 12/12.

Cause: after any app-touching action the resolver marks the turn's focus stale (`ShownResolver.after`, F030
security review: any act can move focus). `ticket_body._focus_fp` then returns None, so the second put's
ticket carries `focus_fp: null`. The client's row 16 (`ActChecks.judgeFocus`) refuses every insert without a
judged focus. It was not the value or the frame: editable rows have no content in their fingerprint, and a
moved frame would have been `stale_target` at the brain's step check, not the client's `focus_changed`.

## Decision

The brain already observes fresh right before every put (ADR 0038 step check). When that observation passes
and shows **exactly one** focused element **whose fingerprint is the put's judged target fingerprint**, that
fingerprint becomes the put's `focus_fp` (`session_steps.before_step` → `ShownResolver.rebind_put_focus`;
`ticket_body._focus_fp` reads `put_focus`).

Bounds:
- Put only. `keys` keep the one-keystroke-per-observation rule; `focused()` (what hard-deny, the label stage,
  intent and the name floor read) stays stale, so no gate judgment changes.
- One action id only; `after()`, `load()` and `clear()` end it. The ticket uses it only if it still equals the
  shown target's fingerprint.
- The ticket's gen, target and everything else stay the turn's judged values.
- The client is unchanged: it still requires, in its own fresh walk, the focused row to have that fingerprint
  uniquely and to be the target node.
- Focus elsewhere, nowhere or on several elements: no re-bind, the ticket has no focus and the client refuses
  (`focus_changed`), as before.

## Why not the alternatives

- Excluding value or frame from `focus_fp`: not the cause (see Context).
- Always using the target's fingerprint as a put's focus: drops the brain's evidence that the target is
  focused; the re-bind keeps fresh evidence from an observation taken right before the act.
- Un-staling `focused()` after a step check: would widen what keys may do with a fresh-but-unjudged focus.

## Tests

`tests/e2e/test_run_cli_live_two_puts.py` (fake client: two puts verified; focus moved or gone is not
re-bound), `tests/unit/session/test_put_focus_rebind.py`.
