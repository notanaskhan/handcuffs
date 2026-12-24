"""Parts of `hc run`'s planner turn moved out of run_once.py so it stays under the size limit (F193 § 2):
the run's settings and I/O, the task check, and the re-plan note. run_once re-exports each name."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from hc.core.clock import Clock
from hc.core.spans import SpanRecorder
from hc.prompts.planner import PLANNER_BUDGET_TOKENS, TASK_MAX
from hc.session import run_text as text
from hc.session.live_confirm import LiveConfirm
from hc.session.observe_once import REPLY_GRACE_S, GenFloor, Inbox, Outcome
from hc.session.replan import Progress, Retry, Stale, note, retry_note
from hc.session.session import Session
from hc.session.task_loop import MAX_STEPS


@dataclass(kw_only=True)
class RunSettings:
    """The session config of one run. `provider`/`model` are set only by tests (a FakeProvider); the CLI
    leaves them None and the planner comes from routing.toml (hc.session.planner_route)."""

    provider: Any = None
    model: str | None = None
    budget_tokens: int = PLANNER_BUDGET_TOKENS
    reply_grace_s: float = REPLY_GRACE_S
    custom_host: bool = False  # F116: from the planner route; a custom host is never priced
    decisions_provider: Any = None  # F092: tests only (a FakeProvider for the decisions job), like `provider`
    decisions_model: str | None = None
    loop: bool = True  # F068: in Live, plan again after each turn until done / fail / ask / the step cap
    max_steps: int = MAX_STEPS  # F068: input steps per task (each launch is one; a turn with none is one)
    acting: str = "ax"  # vision-core (ADR 0073): "vision" runs the computer-use loop (routing.toml [planner])
    cu_provider: Any = None  # vision-core: the CuProvider (routing builds it; tests pass a fake)
    cu_prewarm: Any = None  # vision-p2 (ADR 0076): the app tree's hc.cu.prewarm.Prewarm (early transcript)
    follow_ups: Any = None  # task-stream: the running app task's hc.session.follow_ups.FollowUps
    asked_reader: Any = None  # ADR 0081: hc.session.asked_read.AskedReader (None: no asked sends, cards)


@dataclass(kw_only=True)
class TurnIO:
    send: Callable[[Any], Any]
    inbox: Inbox
    lost: asyncio.Event
    clock: Clock
    timing: SpanRecorder | None
    out: Callable[[str], None]
    err: Callable[[str], None]
    confirm: LiveConfirm | None = None  # F183: armed Live `hc run` only
    floor: GenFloor = field(default_factory=GenFloor)  # F050/F051 § 11.1: every observe of this run
    # F068: the answer channel for `ask` (the shown question -> the user's answer, None: no answer). None: the
    # run has no channel, so an `ask` pauses the task.
    ask: Callable[[str], Awaitable[str | None]] | None = None
    # launch v0.1 (app channel 1.13): the task's closing sentence, handed straight to the app's feed (never
    # put in a record or a log line). None: no app (hc run prints it in the done line as before).
    answered: Callable[[str], None] | None = None
    asked: Callable[[str], None] | None = None  # v0.2: a vision `ask_user` question, for the app's result


def check_task(task: str) -> Outcome | None:
    """A task over its raw cap is refused (exit 2), never silently cut (F015 note)."""
    if not task.strip():
        return Outcome(text.EXIT_USAGE, stderr=text.TASK_EMPTY)
    if len(task) > TASK_MAX:
        return Outcome(text.EXIT_USAGE, stderr=text.task_too_long(TASK_MAX))
    return None


def replan_note(session: Session, io: TurnIO, tag: str, got: Stale | Retry, tries: int,
                progress: Progress) -> str:  # fmt: skip
    """The re-plan's fixed line and the next turn's one fixed note (integers and closed enums only)."""
    if isinstance(got, Stale):
        io.err(f"{tag} {text.replanning(got.step, progress.stale())}")
        return note(got.step, progress.verified)
    io.err(f"{tag} {text.retrying(got.why.value, progress.verified + 1, tries)}")
    consecutive = session.outcomes.consecutive(str(session.agent.id), session.target.bundle_id)
    return retry_note(got, done=progress.verified, consecutive=consecutive)
