"""Act on partial speech (ADR 0086): run an early opening's opening steps before the user finishes speaking.

The tree's actor (hc.session.early_session) builds a session for the front app (Live only, no task running)
and calls `run` with the early opening's state and client and the batch hc.cu.early_gate allowed. `run` is the
same path as a task's batch: hc.cu.calls.Runner (hit-test where needed, the gate, the ticket, the client),
with two narrowings:
- `EarlyRunner` posts a step only on a plain `allow` from the gate: a card, a hold, a heads-up, a countdown or
  anything else stops the early run with NOT_EARLY (nothing is posted, nothing is asked: the task decides);
  when nothing at all was posted the result is None and the task runs the batch itself, as without this;
- the first step that doesn't run halts the rest (the docs' halt text), exactly like a task's batch.
The session's asked words are empty (nothing the user said can unlock a send here).

`adopt` hands the result to the task that claims the opening (hc.cu.loop): its steps count as the task's,
the batch isn't run again, and `early_ms` is how long before the task started the first early action landed
(first_action_ms is then 0: the action came before the end of speech).
"""

from dataclasses import dataclass, field
from typing import Any, Final

from hc.act.dispatcher import Dispatched
from hc.core.action import Action
from hc.core.ids import TurnId
from hc.cu.actions import TOOLSET
from hc.cu.calls import HALT, Runner, State
from hc.cu.early_gate import MAX_STEPS
from hc.providers.computer_use import CuResult
from hc.safety.gate import Outcome

NOT_EARLY: Final = ("Not done: this step had to wait until the user finished speaking. They have now; do it "
                    "if it is still needed.")  # fmt: skip


@dataclass
class EarlyRan:
    """What ran early: one result per call of the batch, the steps' kinds, inputs posted, and when the first
    action was done (monotonic seconds) or None."""

    results: tuple[CuResult, ...]
    kinds: list[str] = field(default_factory=list)
    posted: int = 0
    first_at: float | None = None


@dataclass
class EarlyIO:
    inbox: Any
    confirm: Any = None  # never a card early


class EarlyRunner(Runner):
    async def _card(self, action: Action, done: Dispatched) -> Dispatched | str:
        decision = done.decision
        if done.event == "denied":
            return done
        if done.event == "ready" and decision is not None and decision.outcome is Outcome.ALLOW:
            return done
        return NOT_EARLY


async def run(session: Any, inbox: Any, client: Any, state: State,
              batch: tuple[dict[str, Any], ...]) -> EarlyRan | None:  # fmt: skip
    """Run `batch` on `session` (claimed and begun here; claims released and the turn ended after). None when
    nothing was posted: the task then runs the batch itself, through its own session."""
    from hc.cu.loop import _begin  # the loop's own turn start (Live only when armed)

    if session.claim_target() is not None:
        return None
    try:
        _begin(session)
        if session.apps is not None:
            await session.apps.start()
        runner = EarlyRunner(session, EarlyIO(inbox), client, state, TurnId.new(), cap=MAX_STEPS)
        results: list[CuResult] = []
        failed = False
        for call in batch:
            if failed or session.stopped:
                results.append(_halt(call))
                continue
            got = await runner.run(call)
            results.append(got)
            failed = got.is_error
        first = state.first_action_ms
        if not runner.posted:
            return None
        return EarlyRan(results=tuple(results), kinds=list(runner.kinds), posted=runner.posted,
                        first_at=None if first is None else state.started + first / 1000)  # fmt: skip
    finally:
        session.end_turn()
        session.release_claims()


def adopt(task: State, early: State, ran: EarlyRan) -> int:
    """The claiming task takes over the early steps; returns early_ms (0 when none ran before it started)."""
    task.steps, task.last = early.steps, early.last
    task.screen_ms += early.screen_ms
    task.screens += early.screens
    task.gate_ms += early.gate_ms
    if ran.first_at is None:
        return 0
    ahead = task.started - ran.first_at
    if ahead >= 0:
        task.first_action_ms = 0
        return int(ahead * 1000)
    task.first_action_ms = int(-ahead * 1000)
    return 0


def _halt(call: dict[str, Any]) -> CuResult:
    toolset = TOOLSET if call.get("toolset_name") == TOOLSET else None
    return CuResult(str(call.get("id", "")), toolset, text=HALT, is_error=True)
