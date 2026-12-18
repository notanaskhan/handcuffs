# 0047 — Step outcome model: kind, cause, effect; judged done is never checked

**Status:** accepted for the build (F061, 2026-12-18). Contract: docs/sprints/F061.md with Rev 2 (§ 11, evaluator
approved). Evaluator verdict on the build and the security review are still pending.

## Context

Spec B-9 says every action is verified by reading back its effect, and a success code alone is never success.
The client already tells verified from failed for a press (ADR 0040) and an insert (ADR 0041). Before F061 the
brain treated the `act_result` status as a plain string: anything but `verified` ended the turn.

That left four gaps:
- nothing told F067 whether a retry could double an effect;
- a posted key was reported `verified` with no read-back;
- unverifiable steps were never checked;
- there was no task summary and no per-app failure count.

## Decisions

### 1. One outcome per sent act (`hc/session/outcome.py`)

`classify(verb, status, reason, act_us, bound)` returns `kind`, `cause` and `effect`. First match wins:

| Input | kind / cause / effect |
|---|---|
| not bound (the act's action id or agent isn't the step's) | unverifiable / unbound / maybe |
| no answer in time; a stop ended the wait | unverifiable / no_answer or stopped / maybe |
| a status/reason pair the schema doesn't allow (a reason on verified/unverifiable, none on failed/refused, a reason from the other status's enum), or an unknown status or reason | unverifiable / unknown_reason / maybe |
| verified without `act_us` | unverifiable / inconsistent / maybe |
| verified `keys` | unverifiable / no_readback / maybe |
| verified | verified / — / changed |
| unverifiable | unverifiable / — / maybe |
| refused `keys`, or refused with `act_us` set | refused / reason / maybe |
| refused | refused / reason / none |
| failed with no `act_us`, or failed/stale, failed/unsupported | failed / reason / none |
| failed, otherwise | failed / reason / maybe |

Notes on some rows:
- **Keys.** A posted key has no read-back (the client answers `verified` with `verify_us` 0), so it is not
  `checked`. The turn effect and the re-plan note's done-count keep reading the wire status. Lowering that count
  would invite a second cmd+n.
- **Already-running launch.** The client answers `verified` with `act_us 0`. That is a real read-back (the app
  is running), so it classifies as verified / changed. Here "changed" means "the intended state holds", not
  "this act changed it". F067 must not treat it as a fresh effect to undo or retry.

### 2. Effect drives F067's retry policy

- `none`: the client guarantees nothing changed (ADR 0041's list, refusals before any key went out). A retry
  can't double an effect, but it still goes through the full gate and a fresh observe.
- `maybe` / `changed`: never auto-retry. Re-observe and let the planner decide within the 2-retry cap.
- Confirm-class actions (send, delete, quit, spend, grant) are never auto-retried at all.

F061 itself never retries, re-sends or re-plans. A `step_done` result is only stored.

### 3. The unverifiable check

The check runs for an `unverifiable` outcome caused by the client, no answer, an inconsistent or unknown answer,
or an unbound result. It runs only in Live and never after a stop. Steps:
1. **The question.** `step_done.v1` with `verify = unverifiable`.
2. **The "before" state.** The `selected` flag of the step check's row for the judged target, else the turn
   table's row.
3. **The "after" state.** One fresh step observe (`observe.step = true`), matched by the judged fingerprint
   exactly once, never by ref. It is skipped for a lost client and for model-exempt actions. It must come from
   the same app and pid.
4. **What is sent.** Both Readbacks carry only `selected`: no value, no window title, no wire readback.
5. **Model exemption.** The decisions model is never asked for:
   - a secure target;
   - a target the resolver no longer shows;
   - Private mode;
   - `put` or `keys`.

   For these only the heuristic runs, else the default `unsure`.
6. **The result.** A model `done` is `judged_done`, shown as "judged done (not checked)" and never counted as
   checked. `unsure`, a timeout, a malformed answer and offline are all `unverified`.

So the decisions route receives risk.v1's fields plus two booleans. ADR 0018's "Later checks" is narrowed
accordingly (dated note there). Widening the Readback needs ADR 0018 Consequences and the S-14 disclosure first.

### 4. Records, counters, summary (`hc/session/outcome_log.py`, `hc/session/verify_step.py`)

- **Recorded steps.** Only a sent act is recorded: never a gate denial, an unsent act or a bring-forward.
- **The outcome record.** One JSON record per step, with ids and closed enums only.
- **Counters.** Per (agent, bundle id), in memory only (never on disk): counts per kind and `consecutive`.
  - `consecutive` counts failed and unverifiable steps and resets only on checked.
  - A refused step and a posted key neither count nor reset it.
- **The summary.** One per `hc run`, from a `finally` around the turn loop, so cancel and internal errors still
  print it. It is printed only when there is at least one record.
  - Fixed order, zero categories omitted: checked · judged done (not checked) · couldn't check · sent, not
    checked · not done · refused.
  - The JSON record adds per-app counts.
  - F068 owns done / partly / could not.

- **A cancelled wait.** If a tracked stop cancels the turn while it waits for a sent act's result, the act is
  still settled. `ActSender.take_written()` hands back the written act once and prints the stopped `result:`
  line. The run's `finally` records it as unverifiable / stopped / maybe before the summary. F062 reuses this
  hook.

### 5. The failure note (built, not wired)

`failure_note(step, outcome, done, consecutive)` is one fixed line with integers and enum values only. F067 sends
it to the planner. A guardrail keeps it unreferenced until then.

### 6. Client: "may have acted" is never "refused"

- **Press.** `invalidElement` from the press call answers `unverifiable` instead of `refused/stale`. The element
  vanished after a press that may have landed, so F050's automatic re-plan must not press again (backlog F057
  LOW-1). A target that vanished before the press stays `refused/stale`.
- **Keys.** Once the key down went out, a stop, a disarm or a sealed down answers `unverifiable` with `act_us`,
  never `refused`.

## Costs

The verified, failed, refused and posted-key steps add no time. An unverifiable step (which ends the turn) adds
at most:
- the after-observe, bounded at 2.25 s;
- the check, 0.4 s + 0.05 s.

That is 2.70 s at most, or 0.45 s when the client is lost.

## Residuals (for the security review)

- A label that changes on its own can still make a no-op press read `verified` (ADR 0040). F061 doesn't
  second-guess a client `verified`.
- The "after" observe sees the whole window. Only one boolean leaves it, and nothing reaches a prompt but that.
- `judged_done` from a model with only two booleans is weak evidence. It is never shown as checked and never
  continues the turn.

## Sources

No new dependency or Apple API. The client changes reuse ADR 0040's press outcome and ADR 0033's keys executor.
