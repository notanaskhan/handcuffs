"""F040 rev 2: the single observe producer refuses locally when the agent may not read."""

import asyncio
import dataclasses
from typing import Any

import pytest

from hc.act.observe import Refused, build_observe
from hc.core.ids import AgentId
from hc.core.refs import AgentRef, AppRef
from hc.safety.labels import LABEL_RULES, Labels, may_observe
from hc.wire.codec import Observe

AGENT = AgentRef(id=AgentId("agt_1"), name="Ada")
OTHER = AgentRef(id=AgentId("agt_2"), name="Bo")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=10, name="Notes")
READS = Labels(agent=AGENT, reads=True)


class FakeClient:
    """Records every message it is given."""

    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send(self, message: Any) -> None:
        self.sent.append(message)


async def request(client: FakeClient, labels: object, agent: AgentRef = AGENT) -> Observe | Refused:
    """What the session does: build through the producer, send only an Observe."""
    built = build_observe(agent, NOTES, labels, budget_ms=150, ts_ns=1)  # type: ignore[arg-type]
    if type(built) is Observe:
        await client.send(built)
    return built


@pytest.mark.parametrize(
    "labels",
    [None, Labels(), Labels(agent=AGENT), Labels(agent=AGENT, types=True, sends=True, spends=True),
     Labels(reads=True), {"reads": True}, True],
)  # fmt: skip
def test_reads_off_sends_nothing(labels: object) -> None:
    client = FakeClient()
    got = asyncio.run(request(client, labels))
    assert got == Refused("label.reads")
    assert client.sent == []


def test_another_agents_labels_are_unknown() -> None:
    client = FakeClient()
    got = asyncio.run(request(client, dataclasses.replace(READS, agent=OTHER)))
    assert got == Refused("label.unknown")
    assert client.sent == []


def test_reads_on_builds_one_observe() -> None:
    client = FakeClient()
    got = asyncio.run(request(client, READS))
    assert type(got) is Observe
    assert client.sent == [got]
    assert (got.type, got.agent, got.v, got.ts_ns) == ("observe", "agt_1", 1, 1)
    assert (got.body.app.bundle_id, got.body.app.pid, got.body.budget_ms) == ("com.apple.Notes", 10, 150)
    assert got.body.private_app is None and got.body.find is None
    assert got.id.startswith("msg_")


def test_find_and_private_app_pass_through() -> None:
    # F042: the private app must be the target itself (any other app is refused: test_observe_private.py)
    got = build_observe(AGENT, NOTES, READS, budget_ms=5, ts_ns=2, find="Send", private_app=NOTES.bundle_id)
    assert type(got) is Observe
    assert (got.body.find, got.body.private_app) == ("Send", NOTES.bundle_id)


@pytest.mark.parametrize("budget", [0, 5001, True])
def test_bad_budget_raises(budget: object) -> None:
    with pytest.raises(ValueError):
        build_observe(AGENT, NOTES, READS, budget_ms=budget, ts_ns=1)  # type: ignore[arg-type]


def test_bad_agent_or_app_raises() -> None:
    with pytest.raises(TypeError):
        build_observe("agt_1", NOTES, READS, budget_ms=5, ts_ns=1)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        build_observe(AGENT, "com.apple.Notes", READS, budget_ms=5, ts_ns=1)  # type: ignore[arg-type]


def test_refused_ids_are_label_rules() -> None:
    assert {"label.reads", "label.unknown"} <= LABEL_RULES
    with pytest.raises(ValueError):
        Refused("deny.secure_field")


def test_may_observe() -> None:
    assert may_observe(READS, AGENT) is True
    assert may_observe(READS, OTHER) is False
    assert may_observe(READS, "agt_1") is False  # type: ignore[arg-type]
    for bad in (None, Labels(), Labels(reads=True), {"reads": True}, "reads", True):
        assert may_observe(bad, AGENT) is False
    with pytest.raises(TypeError):
        may_observe(READS)  # type: ignore[call-arg]  # the agent is required


def test_step_passes_through_and_defaults_to_false() -> None:
    # F051 (protocol v1.4): a step observe tells the client to keep the turn's act records as they are.
    plain = build_observe(AGENT, NOTES, READS, budget_ms=5, ts_ns=2)
    step = build_observe(AGENT, NOTES, READS, budget_ms=5, ts_ns=2, step=True)
    assert type(plain) is Observe and type(step) is Observe
    assert plain.body.step is False and step.body.step is True
