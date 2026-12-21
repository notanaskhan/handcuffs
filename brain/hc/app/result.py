"""A bar task's outcome (F180 contract § 1.3 as replaced by Rev 2 R1/R2; ADR 0036). Pure and total: every
stage, exit code and count combination maps to exactly one (outcome, reason) from the schema enums.

First match wins (row 0, F185: a task replaced while it ran → stopped/replaced):
1. queued but never started (a stop, `bye` or channel error came first) → stopped;
2. stopped while it ran: a lost client that exited "not trusted" (code 3: no Accessibility; the link reads the
   client's exit code and the tree passes it to AppTasks.abandon) → failed/not_trusted; any other lost client
   → failed/client_lost; any other stop source → stopped;
3. a pre-turn stage failed → its fixed reason;
4. the turn ended with a non-zero code → one row per code (F120: a Live turn discarded because the client
   refused or failed an act, code 11 with `act_failed`, is judged from the counts instead);
5. code 0 → from the counts: internal, then confirmations (an app tree can't answer one: F101 I6; F153
   replaces this row), then `ask`, then `fail`, then planned/denied.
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
    16: "vision",
}  # fmt: skip
TURN_DISCARDED: Final = 11  # run_text.EXIT_TURN
LOST_NOT_TRUSTED: Final = 3  # observe_text.EXIT_NOT_TRUSTED: a client that left with no Accessibility
PRE: Final[dict[str, Reason]] = {"check": "bad_task", "resolve": "unknown_app", "route": "no_planner"}


def classify(
    stage: Stage, code: int, counts: Counts, stop: str | None, *, replaced: bool = False
) -> tuple[Outcome, Reason | None]:
    """`stop` is the StopSwitch source when the tree was stopped while this task was current, else None.
    `replaced` (F185 row 0): a new task cancelled this one while it ran; that came first, so it wins."""
    if replaced:
        return "stopped", "replaced"
    if stage == "queued":
        return "stopped", None
    if stop is not None or (stage == "turn" and code in STOP_CODES):
        if stop != "peer_lost":
            return "stopped", None
        return ("failed", "not_trusted") if code == LOST_NOT_TRUSTED else ("failed", "client_lost")
    if stage in PRE:
        return "failed", PRE[stage]
    if stage == "build":
        return "failed", BUILD.get(code, "internal")
    if code == TURN_DISCARDED and counts.act_failed > 0:
        return _from_counts(counts)
    if code != 0:
        return "failed", TURN.get(code, "internal")
    return _from_counts(counts)


def _from_counts(c: Counts) -> tuple[Outcome, Reason | None]:
    if c.internal > 0:
        return "failed", "internal"
    if c.confirm > 0:
        return "cancelled", "confirm_unavailable"
    if c.ask > 0:
        return "cancelled", "needs_answer"
    if c.fail > 0:
        return "failed", "gave_up"
    if c.planned > 0:
        return ("done", None) if c.denied == 0 else ("partial", None)
    if c.denied > 0:
        return "failed", "all_denied"
    return "failed", "nothing_planned"
