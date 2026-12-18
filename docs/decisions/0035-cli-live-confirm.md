# 0035 — The Live must-approve card in `hc run`

**Status:** accepted (F183, 2026-12-17; contract docs/sprints/F183.md Rev 2, approved by the evaluator)

**Context.**
- The first demo is typed commands in `hc run --live` (launch.md L19). "Quit Chrome" is `keys cmd+q`, which is
  `always_confirm.quit`, so it needs a confirm card in the CLI.
- F049 sends acts but leaves every Live confirm-class decision `held`, and no production code built a
  `ConfirmQueue`. F068 (the turn loop) will own confirmations later; F153 (the pop-up) owns the app tree.
- The terminal can't tell whether it is visible behind the driven app (F044 security review), so a heads-up
  countdown that proceeds on silence is not consent there.

**Decision.**
- **One queue per armed Live run.** `run_cmd._live_confirm` builds one `ConfirmQueue` with the F043
  `TerminalPrompter`, only after `arm_live` armed the run, and registers it with the run's `StopSwitch`.
  Rehearsal, a wrong phrase, no tty and a refused arm build none (guardrail `test_live_confirm_static.py`).
- **`hc.session.live_confirm.LiveConfirm`.** `run_once` hands it a `held` Live confirm-class decision for an input
  verb while armed (`wants`). `resolve`:
  - builds the F138 request with `tier=Tier.MUST`, always: heads-up decisions are shown as must-approve, and no
    countdown ever runs in the CLI until F153;
  - holds the session's input (`Session.hold`) and the run's output (`hc.cli.out_hold.OutputHold`) while the card
    is up, and releases both in a `finally`;
  - asks `ConfirmQueue.confirm(..., waited=session.mark_waited)`; only a `ConfirmedDecision` goes on to
    `Session.submit_confirmed` (F179 re-observe first, then one ticket, then F049's send).
- **Only the exact line `y⏎` or `Y⏎` approves.** `confirm_types.judge` no longer strips a missing newline
  (F138 security review (a)). `n⏎`/`N⏎` declines; anything else is other input.
- **Endings.** Any non-Yes (decline, timeout, other input, no terminal, piped stdin, prompter error, a moved
  claim) prints one fixed `declined:` line plus a JSON record and exits 11, with no cost line, and nothing
  more of the turn is gated. A stop is the stop outcome (exit 15; a lost client 6; SIGINT stays 130). A
  confirmed result that wasn't sent (held, ticket refused, Private mode, unknown ref, re-check refusal) also ends
  the turn (11, or 15 when stopped).
- **Telemetry.** One `confirm` span per card (how long it was up, outcome yes/no/timeout/cancelled/stopped/error,
  no text). It is the user's wait, never agent latency: no bench row or turn total reads it.
- **`run_one` takes `card=`**, passed only by `run_cmd` once armed; `hc session` (the app tree) never passes one
  (guardrail), so the app path stays card-free until F153.

**Found while building.** F179's re-check recorded a `recheck` span that wasn't in `telemetry.timing.SPANS` and
used rule ids as outcomes, so a real timing log raised after every Yes (an internal error, exit 11). `recheck`
is now an allowed span with outcomes ok / stale / error (`refocus.RECHECK_CODES`).

**Consequences.**
- The demo's "quit Chrome" works in `hc run --live` with a card; the app tree still cancels confirm-class steps.
- F068 absorbs `LiveConfirm` into the turn loop (re-plan after a decline instead of ending the run) and keeps
  these tests. F153 replaces the terminal with the pop-up, where heads-up countdowns may come back.
- The heads-up action path `confirm_now` stays unwired (`wired_by="F153"` in the action-path registry).
- Residual: the card goes to the controlling terminal (stdin's device, ADR 0046) and the run's output to stdout; other processes writing to the same
  terminal are not held (the client writes nothing there today).
- Residual closed (fix-child-session, 2026-12-18; ADR 0046 addendum): on macOS a process in hc's session could
  TIOCSTI `y⏎` into the card's terminal. Every child hc starts now leads its own session (no controlling
  terminal, TIOCSTI → EACCES); guardrail G-S1. Processes the user starts in that terminal's session are outside
  hc's control (the same as for any terminal prompt).
