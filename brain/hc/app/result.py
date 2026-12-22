"""A bar task's outcome (F180 contract § 1.3 as replaced by Rev 2 R1/R2; ADR 0036). Pure and total: every
stage, exit code and count combination maps to exactly one (outcome, reason) from the schema enums.

First match wins (row 0, F185: a task replaced while it ran → stopped/replaced):
1. queued but never started (a stop, `bye` or channel error came first) → stopped;
2. stopped while it ran: a lost client that exited "not trusted" (code 3: no Accessibility; the link reads the
   client's exit code and the tree passes it to AppTasks.abandon) → failed/not_trusted; any other lost client
   → failed/client_lost; any other stop source → stopped;
3. (F153) the task's last confirmation pop-up ended without a Yes → `cancelled` with `declined` (No / Cancel),
   `confirm_timeout` (no answer in 30 s) or `confirm_unavailable` (anything else: not shown, hidden, invalid);
4. a pre-turn stage failed → its fixed reason;
5. the turn ended with a non-zero code → one row per code (F120: a Live turn discarded because the client
   refused or failed an act, code 11 with `act_failed`, is judged from the counts instead; chrome-task: so is
   code 11 after an `ask`, the task paused for an answer this tree can't take → cancelled / needs_answer);
6. code 0 → from the counts: internal, then `ask`, then `fail`, then planned/denied. A Rehearsal plan's
   would-ask and would-heads-up steps are planned steps (F153: the bar shows their own progress lines; the
   result no longer says `confirm_unavailable` for a plan nothing was sent for).
"""

from typing import Final, Literal

from hc.app.progress import Counts
from hc.app.task_messages import Outcome, Reason

Stage = Literal["queued", "check", "resolve", "route", "build", "turn"]
STOP_CODES: Final = frozenset({15, 130})
BUILD: Final[dict[int, Reason]] = {8: "self_target", 10: "rules", 12: "claimed"}
TURN: Final[dict[int, Reason]] = {
    2: "bad_task", 3: "not_trusted", 4: "unreachable", 5: "client_lost", 6: "client_lost", 7: "internal",
    8: "self_target", 9: "no_planner", 10: "rules", 11: "planner_failed", 12: "claimed", 14: "internal",
    16: "vision", 17: "no_window",
}  # fmt: skip
TURN_DISCARDED: Final = 11  # run_text.EXIT_TURN
LOST_NOT_TRUSTED: Final = 3  # observe_text.EXIT_NOT_TRUSTED: a client that left with no Accessibility
PRE: Final[dict[str, Reason]] = {"check": "bad_task", "resolve": "unknown_app", "route": "no_planner"}


CARD: Final[dict[str, Reason]] = {
    "no": "declined", "timeout": "confirm_timeout",
    "cancelled": "confirm_unavailable", "error": "confirm_unavailable",
}  # fmt: skip


def classify(
    stage: Stage,
    code: int,
    counts: Counts,
    stop: str | None,
    card: str | None = None,
    *,
    replaced: bool = False,
) -> tuple[Outcome, Reason | None]:
    """`stop` is the StopSwitch source when the tree was stopped while this task was current, else None.
    `card` (F153) is the task's last pop-up ending (hc.session.live_confirm codes), or None.
    `replaced` (F185 row 0): a new task cancelled this one while it ran; that came first, so it wins (a card
    cancelled by the replacement is part of that, never `declined`)."""
    if replaced:
        return "stopped", "replaced"
    if stage == "queued":
        return "stopped", None
    if stop is not None or (stage == "turn" and code in STOP_CODES):
        if stop != "peer_lost":
            return "stopped", None
        return ("failed", "not_trusted") if code == LOST_NOT_TRUSTED else ("failed", "client_lost")
    if card in CARD:
        return "cancelled", CARD[card]
    if stage in PRE:
        return "failed", PRE[stage]
    if stage == "build":
        return "failed", BUILD.get(code, "internal")
    if code == TURN_DISCARDED and (counts.act_failed > 0 or counts.ask > 0):
        return _from_counts(counts)  # chrome-task: a paused ask (no answer channel) is needs_answer
    if code != 0:
        return "failed", TURN.get(code, "internal")
    return _from_counts(counts)


def _from_counts(c: Counts) -> tuple[Outcome, Reason | None]:
    if c.internal > 0:
        return "failed", "internal"
    if c.ask > 0:
        return "cancelled", "needs_answer"
    if c.fail > 0:
        return "failed", "gave_up"
    if c.planned > 0:
        if c.denied == 0:
            return "done", None
        # chrome-typing: steps that failed in the app aren't denials ("Partly finished: 3 not allowed")
        return "partial", "steps_failed" if c.act_failed >= c.denied else None
    if (
        c.denied > 0
    ):  # chrome-task: steps that failed in the app aren't denials ("every step was not allowed")
        if c.act_failed >= c.denied:
            return "failed", "launch_failed" if c.launch_failed > 0 else "steps_failed"
        return "failed", "all_denied"
    return "failed", "nothing_planned"
