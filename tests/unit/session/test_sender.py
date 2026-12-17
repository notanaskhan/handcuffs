"""F030 Rev 2 item 6: the session sends only observe requests that build_observe returned, by identity."""

import copy
import json
from typing import Any

import pytest

from e2e.support import fixture
from hc.core.clock import FakeClock
from hc.safety.labels import Labels
from hc.session.sender import NotSendable, Refused, Sender
from hc.session.session import CLI_RUN_PROFILE, RUN_AGENT
from hc.wire.codec import Act, Observe, parse
from unit.session.run_support import NOTES, observation


class Wire:
    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send(self, message: Any) -> None:
        self.sent.append(message)


def built(sender: Sender) -> Any:
    request = sender.build_observe(RUN_AGENT, NOTES, CLI_RUN_PROFILE, budget_ms=250,
                                   ts_ns=FakeClock().monotonic_ns())  # fmt: skip
    assert isinstance(request, Observe)
    return request


@pytest.mark.asyncio
async def test_a_built_request_is_sent_once() -> None:
    wire = Wire()
    sender = Sender(wire.send)
    request = built(sender)
    await sender.send(request)
    assert wire.sent == [request]
    with pytest.raises(NotSendable):
        await sender.send(request)  # only once
    assert len(wire.sent) == 1


@pytest.mark.asyncio
async def test_hand_built_or_copied_observe_is_rejected() -> None:
    wire = Wire()
    sender = Sender(wire.send)
    request = built(sender)
    forged = parse(request.model_dump_json())
    for other in (forged, copy.copy(request), copy.deepcopy(request)):
        with pytest.raises(NotSendable):
            await sender.send(other)
    assert wire.sent == []


@pytest.mark.asyncio
async def test_any_act_or_other_message_is_rejected() -> None:
    wire = Wire()
    sender = Sender(wire.send)
    act = parse(json.dumps(fixture("act--press")))
    assert isinstance(act, Act)
    for message in (act, observation(), {"type": "observe"}, None):
        with pytest.raises(NotSendable):
            await sender.send(message)
    assert wire.sent == []


@pytest.mark.asyncio
async def test_reads_off_builds_nothing_sendable() -> None:
    wire = Wire()
    sender = Sender(wire.send)
    refused = sender.build_observe(RUN_AGENT, NOTES, Labels(agent=RUN_AGENT), budget_ms=250, ts_ns=1)
    assert isinstance(refused, Refused)
    with pytest.raises(NotSendable):
        await sender.send(refused)
    assert wire.sent == []
