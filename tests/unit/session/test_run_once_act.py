"""F049 (contract § 1.3, evaluator MEDIUM 3, mutant M33): an act whose result isn't `verified` ends the turn
with exit 11 and the rest of the turn's lines are never submitted. Also the stop wiring: Session.halt halts
the act sender, and ActSender.halt empties the outbox (M30)."""

from typing import Any

import pytest

from hc.act.dispatcher import Dispatched
from hc.session import run_text as text
from hc.session.act_send import NO_ANSWER, ActSender
from hc.session.stop import StopSwitch
from hc.wire.outbox import ActOutbox
from unit.session.run_support import lines, new_session, turn

pytestmark = pytest.mark.asyncio


def scripted(session: Any, status: str) -> list[str]:
    """Replace submit: every act comes back sent with `status`. Returns the submitted verbs."""
    seen: list[str] = []

    async def submit(action: Any) -> Dispatched:
        seen.append(action.verb.value)
        return Dispatched(None, "ready", sent=True, status=status)

    session.submit = submit
    return seen


@pytest.mark.parametrize("status", ["refused", "failed", NO_ANSWER, "unverifiable"])
async def test_a_result_other_than_verified_ends_the_turn_with_exit_11(status: str) -> None:
    session = new_session()
    seen = scripted(session, status)
    result = await turn(lines("tap e1", "tap e3"), session=session)
    assert result.code == text.EXIT_TURN
    assert seen == ["tap"]  # the second line was never submitted


async def test_verified_results_run_the_whole_turn() -> None:
    session = new_session()
    seen = scripted(session, "verified")
    result = await turn(lines("tap e1", "tap e3"), session=session)
    assert result.code == text.EXIT_OK and seen == ["tap", "tap"]


class SpySender:
    """Stands in for ActSender at the Session boundary."""

    def __init__(self) -> None:
        self.outbox = ActOutbox()
        self.halted = 0

    def arm_id(self) -> str | None:
        return None

    def halt(self) -> None:
        self.halted += 1

    async def deliver(self, done: Dispatched) -> Dispatched:
        return done


async def test_session_halt_halts_the_act_sender() -> None:
    from hc.core.refs import AppRef
    from hc.session.session import Session

    spy = SpySender()
    switch = StopSwitch()
    Session(target=AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"), self_bundle_ids=frozenset(),
            emit=lambda _: None, stop=switch, acts=spy)  # type: ignore[arg-type]  # fmt: skip
    switch.stop("button")
    assert spy.halted == 1


async def test_act_sender_halt_empties_the_outbox() -> None:
    from unit.session.test_act_send import Rig

    r = Rig()
    await r.ready()
    assert len(r.outbox) == 1
    sender: ActSender = r.sender
    sender.halt()
    assert len(r.outbox) == 0
