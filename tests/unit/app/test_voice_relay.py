"""F102 VoiceRelay (hc.app.voice, ADR 0043; contract § 2, Rev 2 R3/R4/R7/R9/R11b, Rev 3 S3): the brain's
push-to-talk relay between the app channel and the client.

- `listen{start}` is checked in a fixed order (stopped, busy, the [stt] route, the client); F185 (ADR 0051): a
  running task no longer refuses a press (its final transcript replaces the task),
  then `listen{start}` goes to the client and only then the route is warmed.
- statuses and transcripts are forwarded only for the active id; one terminal per id; `max_duration` is not
  terminal; after a stop nothing more is forwarded.
- the relay never starts a task: it has no way to (no AppTasks, no queue).
"""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from hc.app import channel
from hc.app import voice as voice_mod
from hc.app.voice import VoiceRelay
from hc.app.voice_messages import Heard, Mic

UTT = "utt_K3m9Q2x7Z1b5N8c4V6d0"
UTT2 = "utt_Z9y8X7w6V5u4T3s2R1q0"
APP = "com.apple.Notes"


class World:
    def __init__(self, route: Any = "on_device", client_voice: bool = True, send_ok: bool = True) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.mics: list[Mic] = []
        self.heard: list[Heard] = []
        self.stopped = False
        self.send_ok = send_ok
        self.relay = VoiceRelay(mic=self.mics.append, heard=self.heard.append, route=route,
                                stopped=lambda: self.stopped, warm=self.warm)  # fmt: skip
        self.relay.bind(self.to_client, client_voice=client_voice)

    def warm(self, app: str) -> None:
        self.calls.append(("warm", app))

    async def to_client(self, utt: str, op: str) -> bool:
        self.calls.append(("client", utt, op))
        return self.send_ok

    async def listen(self, op: str, utt: str = UTT, app: str | None = None) -> None:
        self.relay.listen(channel.Listen(id=utt, op=op, app=APP if op == "start" and app is None else app))  # type: ignore[arg-type]
        await self.relay.settle()

    def states(self) -> list[tuple[str, str, str | None]]:
        return [(m.id, m.state, m.reason) for m in self.mics]


@pytest.mark.asyncio
async def test_start_sends_to_the_client_first_then_warms() -> None:  # R7, mutant 11
    w = World()
    await w.listen("start")
    assert w.calls == [("client", UTT, "start"), ("warm", APP)]
    assert w.mics == []  # the client reports listening; the relay invents nothing


@pytest.mark.asyncio
async def test_end_and_cancel_go_to_the_client_for_the_active_id_only() -> None:
    w = World()
    await w.listen("start")
    await w.listen("end", UTT2)
    await w.listen("cancel", UTT2)
    await w.listen("end")
    assert w.calls[2:] == [("client", UTT, "end")]


@pytest.mark.parametrize(
    ("world", "reason"),
    [(dict(route="not_on_device"), "stt_not_on_device"), (dict(route="unavailable"), "routing_unavailable"),
     (dict(client_voice=False), "no_client_voice")],
)  # fmt: skip
@pytest.mark.asyncio
async def test_refusals_send_nothing_and_warm_nothing(world: dict[str, Any], reason: str) -> None:  # R9, M25
    w = World(**world)
    await w.listen("start")
    assert w.calls == []
    assert w.states() == [(UTT, "refused", reason)]


@pytest.mark.asyncio
async def test_the_relay_has_no_task_check_any_more() -> None:  # F185 (F102 R11b withdrawn, M13)
    w = World()
    await w.listen("start")
    assert w.calls == [("client", UTT, "start"), ("warm", APP)]
    with pytest.raises(TypeError):
        VoiceRelay(mic=w.mics.append, heard=w.heard.append, route="on_device", tasks_busy=lambda: True,  # type: ignore[call-arg]
                   stopped=lambda: False, warm=w.warm)  # fmt: skip


@pytest.mark.asyncio
async def test_a_second_start_while_one_is_active_is_busy() -> None:
    w = World()
    await w.listen("start")
    await w.listen("start", UTT2)
    assert w.states() == [(UTT2, "refused", "busy")]
    assert w.calls == [("client", UTT, "start"), ("warm", APP)]


@pytest.mark.asyncio
async def test_after_a_stop_start_is_refused_and_nothing_is_forwarded() -> None:  # V4
    w = World()
    await w.listen("start")
    w.stopped = True
    w.relay.client_status(UTT, "listening", None)
    w.relay.client_transcript(UTT, True, "click Increment")
    await w.listen("start", UTT2)
    assert w.heard == []
    assert w.states() == [(UTT2, "refused", "stopped")]


@pytest.mark.asyncio
async def test_a_failed_client_send_ends_the_utterance_as_stopped() -> None:
    w = World(send_ok=False)
    await w.listen("start")
    assert w.states() == [(UTT, "stopped", None)]
    assert ("warm", APP) not in w.calls


@pytest.mark.asyncio
async def test_statuses_and_transcripts_follow_the_active_id_only() -> None:  # R4, V10
    w = World()
    await w.listen("start")
    w.relay.client_status(UTT2, "listening", None)
    w.relay.client_transcript(UTT2, True, "not mine")
    w.relay.client_status(UTT, "listening", None)
    w.relay.client_transcript(UTT, False, "click")
    w.relay.client_status(UTT, "finishing", None)
    w.relay.client_transcript(UTT, True, "click Increment")
    w.relay.client_status(UTT, "finished", None)
    assert w.states() == [(UTT, "listening", None), (UTT, "finishing", None), (UTT, "finished", None)]
    assert [(h.id, h.final, h.text) for h in w.heard] == [
        (UTT, False, "click"),
        (UTT, True, "click Increment"),
    ]


@pytest.mark.asyncio
async def test_max_duration_is_not_terminal() -> None:  # R3, mutant 21
    w = World()
    await w.listen("start")
    w.relay.client_status(UTT, "listening", None)
    w.relay.client_status(UTT, "max_duration", None)
    w.relay.client_transcript(UTT, True, "a long sentence")
    w.relay.client_status(UTT, "finished", None)
    assert [m.state for m in w.mics] == ["listening", "max_duration", "finished"]
    assert [h.text for h in w.heard] == ["a long sentence"]


@pytest.mark.asyncio
async def test_one_terminal_per_id() -> None:  # V13, mutant 28
    w = World()
    await w.listen("start")
    w.relay.client_status(UTT, "cancelled", None)
    w.relay.client_status(UTT, "cancelled", None)
    w.relay.client_status(UTT, "finished", None)
    w.relay.client_transcript(UTT, True, "late")
    await w.listen("end")
    assert w.states() == [(UTT, "cancelled", None)]
    assert w.heard == []
    assert w.calls == [("client", UTT, "start"), ("warm", APP)]


@pytest.mark.asyncio
async def test_after_a_terminal_a_new_start_works() -> None:
    w = World()
    await w.listen("start")
    w.relay.client_status(UTT, "refused", "microphone_denied")
    await w.listen("start", UTT2)
    assert w.calls[-2:] == [("client", UTT2, "start"), ("warm", APP)]


@pytest.mark.asyncio
async def test_a_task_is_blocked_while_the_mic_is_open_until_finishing() -> None:  # security LOW L2, V14
    w = World()
    assert not w.relay.blocks_task()
    await w.listen("start")
    assert w.relay.blocks_task()  # opening: the client hasn't reported anything yet
    w.relay.client_status(UTT, "listening", None)
    assert w.relay.blocks_task()
    w.relay.client_status(UTT, "finishing", None)
    assert not w.relay.blocks_task()  # the final comes now, then `finished`
    w.relay.client_status(UTT, "finished", None)
    assert not w.relay.blocks_task()


@pytest.mark.asyncio
async def test_max_duration_counts_as_finishing_and_a_refusal_unblocks() -> None:
    w = World()
    await w.listen("start")
    w.relay.client_status(UTT, "max_duration", None)
    assert not w.relay.blocks_task()
    refused = World()
    await refused.listen("start")
    refused.relay.client_status(UTT, "refused", "microphone_denied")
    assert not refused.relay.blocks_task()
    early = World(route="not_on_device")
    await early.listen("start")
    assert not early.relay.blocks_task()


@pytest.mark.asyncio
async def test_unbound_relay_refuses_no_client_voice() -> None:
    mics: list[Mic] = []
    relay = VoiceRelay(mic=mics.append, heard=lambda _: None, route="on_device",
                       stopped=lambda: False, warm=lambda _: None)  # fmt: skip
    relay.listen(channel.Listen(id=UTT, op="start", app=APP))
    await relay.settle()
    assert [(m.state, m.reason) for m in mics] == [("refused", "no_client_voice")]


def test_the_relay_cannot_start_a_task() -> None:  # V1/V2, G-V2 (Python side)
    text = Path(voice_mod.__file__).read_text(encoding="utf-8")
    for name in ("app_tasks", "AppTasks", "accept(", "run_one", "queue", "hc.session", "hc.cli"):
        assert name not in text, name
    imports = {line.split()[1] for line in text.splitlines() if line.startswith(("import ", "from "))}
    assert imports <= {
        "asyncio",
        "contextlib",
        "collections",
        "collections.abc",
        "typing",
        "hc.app",
        "hc.app.channel",
        "hc.app.voice_messages",
        "hc.app.voice_cloud",  # ADR 0088: the transcript merge (no task path either)
        "dataclasses",
    }, imports


@pytest.mark.asyncio
async def test_a_raising_warm_never_breaks_the_relay() -> None:
    w = World()

    def boom(_: str) -> None:
        raise RuntimeError("no route")

    w.relay._warm = boom  # type: ignore[attr-defined]
    await w.listen("start")
    w.relay.client_status(UTT, "listening", None)
    assert w.states() == [(UTT, "listening", None)]
    await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_the_speech_pause_warms_the_route_again_once() -> None:
    """speed (ADR 0069): the press's warm is seconds old when the task starts; `finishing` (the endpoint)
    warms again for the same app, once per utterance, and never for another id."""
    w = World()
    await w.listen("start")
    w.relay.client_status(UTT2, "finishing", None)
    assert w.calls == [("client", UTT, "start"), ("warm", APP)]
    w.relay.client_status(UTT, "listening", None)
    w.relay.client_status(UTT, "finishing", None)
    w.relay.client_status(UTT, "max_duration", None)
    assert w.calls == [("client", UTT, "start"), ("warm", APP), ("warm", APP)]


@pytest.mark.asyncio
async def test_a_raising_pause_warm_never_breaks_the_relay() -> None:
    w = World()
    await w.listen("start")

    def boom(app: str) -> None:
        raise RuntimeError("warm failed")

    w.relay._warm = boom  # type: ignore[attr-defined]
    w.relay.client_status(UTT, "finishing", None)
    assert w.relay.blocks_task() is False
    assert w.states()[-1] == (UTT, "finishing", None)
