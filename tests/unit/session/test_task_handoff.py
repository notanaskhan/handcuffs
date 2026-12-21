"""F185 hand-off (hc.session.task_handoff; contract § 0.3, § 2.2, § 2.4, Rev 2 R1, T-H1): write `task_cancel`,
wait for the matching `task_cancelled` within REPLACE_ACK_S, record the `replace` span; a timeout, `failed >
0`, or a client that can't take the cancel stops the tree (`replace_timeout`) and B never starts."""

import asyncio
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.session import task_handoff
from hc.session.stop import StopSwitch
from hc.session.task_handoff import CancelAcks, handoff, task_cancel_message
from hc.wire.act import TaskCancelledBody
from hc.wire.codec import TaskCancelled

AGENT = "agt_cli"
pytestmark = pytest.mark.asyncio


class Spans:
    def __init__(self) -> None:
        self.spans: list[dict[str, Any]] = []

    def span(self, **kw: Any) -> None:
        self.spans.append(kw)


def ack(seq: int, *, agent: str = AGENT, failed: int = 0, hold: str = "none") -> TaskCancelled:
    return TaskCancelled(v=1, id="msg_0000ack0001", agent=agent, ts_ns=1, type="task_cancelled",
                         body=TaskCancelledBody(task_seq=seq, released=1, failed=failed,
                                                hold=hold))  # type: ignore[arg-type]  # fmt: skip


class Client:
    """Answers each task_cancel after `delay_ms` on the fake clock, with `reply` (or nothing)."""

    def __init__(self, acks: CancelAcks, clock: FakeClock, *, delay_ms: int = 40, failed: int = 0,
                 answer: bool = True, agent: str = AGENT, seq_offset: int = 0) -> None:  # fmt: skip
        self.acks, self.clock, self.delay_ms = acks, clock, delay_ms
        self.failed, self.answer, self.agent, self.seq_offset = failed, answer, agent, seq_offset
        self.sent: list[Any] = []

    async def send(self, message: Any) -> None:
        self.sent.append(message)
        if self.answer:
            asyncio.get_running_loop().call_soon(self._reply, message.body.task_seq)

    def _reply(self, seq: int) -> None:
        self.clock.advance(self.delay_ms * 1_000_000)
        self.acks.deliver(ack(seq + self.seq_offset, agent=self.agent, failed=self.failed))


async def run(client: Client, switch: StopSwitch, clock: FakeClock, spans: Spans, *, client_ok: bool = True,
              limit_s: float = 2.0) -> bool:  # fmt: skip
    return await handoff(send=client.send, acks=client.acks, agent=AGENT, seq=3,
                         start_ns=clock.monotonic_ns(), clock=clock, timing=spans, app="com.apple.Notes",
                         switch=switch, client_ok=client_ok, limit_s=limit_s)  # fmt: skip


async def test_replace_span_fields_and_budget() -> None:  # step 8
    clock, switch, spans = FakeClock(), StopSwitch(), Spans()
    client = Client(CancelAcks(), clock)
    assert await run(client, switch, clock, spans)
    assert [m.type for m in client.sent] == ["task_cancel"]
    sent = client.sent[0]
    assert sent.agent == AGENT and sent.body.task_seq == 3
    assert spans.spans == [{"agent": AGENT, "span": "replace", "ms": 40.0, "app": "com.apple.Notes",
                            "outcome": "acked"}]  # fmt: skip
    assert spans.spans[0]["ms"] <= 100 and not switch.stopped


async def test_ack_timeout_stops_the_tree() -> None:  # T-H1, M16
    clock, switch, spans = FakeClock(), StopSwitch(), Spans()
    client = Client(CancelAcks(), clock, answer=False)
    assert not await run(client, switch, clock, spans, limit_s=0.2)  # no ack: a short bound
    assert switch.source == "replace_timeout" and spans.spans[0]["outcome"] == "timeout"


async def test_failed_ups_stop_the_tree() -> None:  # Rev 2 R1, M28
    clock, switch, spans = FakeClock(), StopSwitch(), Spans()
    client = Client(CancelAcks(), clock, failed=1)
    assert not await run(client, switch, clock, spans)
    assert switch.source == "replace_timeout" and spans.spans[0]["outcome"] == "failed"


async def test_a_client_without_task_cancelled_is_failed_closed() -> None:
    clock, switch, spans = FakeClock(), StopSwitch(), Spans()
    client = Client(CancelAcks(), clock)
    assert not await run(client, switch, clock, spans, client_ok=False)
    assert client.sent == [] and switch.source == "replace_timeout"


@pytest.mark.parametrize(("agent", "offset"), [("agt_session", 0), (AGENT, 1)])
async def test_an_ack_for_another_seq_or_from_agt_session_is_ignored(agent: str, offset: int) -> None:
    clock, switch, spans = FakeClock(), StopSwitch(), Spans()
    client = Client(CancelAcks(), clock, agent=agent, seq_offset=offset)
    assert not await run(client, switch, clock, spans, limit_s=0.2)
    assert switch.source == "replace_timeout"


async def test_the_message_is_agent_scoped_and_carries_no_text() -> None:
    message = task_cancel_message(AGENT, 7, 123)
    assert message.agent == AGENT and message.type == "task_cancel" and message.body.task_seq == 7
    assert set(message.body.model_dump()) == {"task_seq"}


async def test_the_bound_covers_the_client_release() -> None:  # Rev 2 R3
    assert task_handoff.REPLACE_ACK_S == 2.0


@pytest.mark.timing
async def test_a_hung_unwind_is_a_replace_timeout_stop() -> None:  # security review L1, M44
    clock, switch, spans = FakeClock(), StopSwitch(), Spans()
    client = Client(CancelAcks(), clock)
    loop = asyncio.get_running_loop()
    start = loop.time()
    ok = await handoff(send=client.send, acks=client.acks, agent=AGENT, seq=3, start_ns=clock.monotonic_ns(),
                       clock=clock, timing=spans, app="com.apple.Notes", switch=switch, client_ok=True,
                       limit_s=0.2, unwound=asyncio.Event())  # fmt: skip
    assert not ok and switch.source == "replace_timeout" and loop.time() - start < 1.0
    assert spans.spans[0]["outcome"] == "timeout"


@pytest.mark.timing
async def test_the_hand_off_waits_for_the_unwind() -> None:  # L1
    clock, switch, spans = FakeClock(), StopSwitch(), Spans()
    client = Client(CancelAcks(), clock)
    unwound = asyncio.Event()
    asyncio.get_running_loop().call_later(0.05, unwound.set)
    ok = await handoff(send=client.send, acks=client.acks, agent=AGENT, seq=3, start_ns=clock.monotonic_ns(),
                       clock=clock, timing=spans, app="com.apple.Notes", switch=switch, client_ok=True,
                       limit_s=1.0, unwound=unwound)  # fmt: skip
    assert ok and unwound.is_set() and not switch.stopped and spans.spans[0]["outcome"] == "acked"
