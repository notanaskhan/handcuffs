"""ADR 0088: the relay with cloud speech: one final per id (the cloud's if it has one, else the device's),
the final before the terminal, the cloud's end of turn ending the client's utterance, silent fallback."""

from collections.abc import Callable
from typing import Any

import pytest

from unit.app.test_voice_relay import UTT, UTT2, World


class Timers:
    def __init__(self) -> None:
        self.pending: list[tuple[float, Callable[[], None]]] = []

    def later(self, delay: float, callback: Callable[[], None]) -> Any:
        entry = (delay, callback)
        self.pending.append(entry)
        timers = self

        class Handle:
            def cancel(self) -> None:
                if entry in timers.pending:
                    timers.pending.remove(entry)

        return Handle()

    def fire(self) -> None:
        pending, self.pending = self.pending, []
        for _delay, callback in pending:
            callback()


def cloud_world(wanted: bool = True) -> tuple[World, Timers, list[str]]:
    w = World(route="cloud")
    timers, eager = Timers(), []
    w.relay.bind_cloud(lambda: wanted, eager=eager.append, later=timers.later)
    return w, timers, eager


def heard(w: World) -> list[tuple[bool, str]]:
    return [(h.final, h.text) for h in w.heard]


@pytest.mark.asyncio
async def test_cloud_final_wins_and_comes_before_the_terminal() -> None:
    w, _timers, eager = cloud_world()
    await w.listen("start")
    assert w.relay.streams(UTT)
    w.relay.client_status(UTT, "listening", None)
    w.relay.client_transcript(UTT, False, "open safar")  # on-device caption until the cloud speaks
    w.relay.cloud_partial(UTT, "open safari")
    w.relay.client_transcript(UTT, False, "open safari an")  # dropped: the cloud has spoken
    w.relay.cloud_eager(UTT, "open safari")
    w.relay.client_status(UTT, "finishing", None)
    w.relay.client_transcript(UTT, True, "open safari an")
    assert heard(w)[-1] == (False, "open safari")  # held: the cloud final is awaited
    w.relay.client_status(UTT, "finished", None)
    assert w.states()[-1] == (UTT, "finishing", None)  # the terminal is held too
    w.relay.cloud_final(UTT, "open Safari")
    assert heard(w) == [(False, "open safar"), (False, "open safari"), (False, "open safari"),
                        (False, "open Safari"), (True, "open Safari")]  # fmt: skip
    assert w.states()[-1] == (UTT, "finished", None)
    assert eager == ["open safari"]
    assert ("client", UTT, "end") not in w.calls  # the client had already finished


@pytest.mark.asyncio
async def test_cloud_end_of_turn_ends_the_client_utterance() -> None:
    w, _timers, _eager = cloud_world()
    await w.listen("start")
    w.relay.client_status(UTT, "listening", None)
    w.relay.cloud_final(UTT, "play some jazz")
    await w.relay.settle()
    assert ("client", UTT, "end") in w.calls
    w.relay.client_status(UTT, "finishing", None)
    w.relay.client_transcript(UTT, True, "play sum jazz")
    w.relay.client_status(UTT, "finished", None)
    finals = [h for h in w.heard if h.final]
    assert [(h.id, h.text) for h in finals] == [(UTT, "play some jazz")]
    assert w.states()[-1] == (UTT, "finished", None)


@pytest.mark.asyncio
async def test_no_cloud_final_falls_back_after_the_wait() -> None:
    w, timers, _eager = cloud_world()
    await w.listen("start")
    w.relay.client_status(UTT, "listening", None)
    w.relay.client_status(UTT, "finishing", None)
    w.relay.client_transcript(UTT, True, "open notes")
    w.relay.client_status(UTT, "finished", None)
    assert [h for h in w.heard if h.final] == []
    timers.fire()
    assert heard(w) == [(True, "open notes")] and w.states()[-1] == (UTT, "finished", None)
    w.relay.cloud_final(UTT, "late")  # after the final: dropped
    assert heard(w) == [(True, "open notes")]


@pytest.mark.asyncio
async def test_cloud_failure_falls_back_at_once() -> None:
    w, timers, _eager = cloud_world()
    await w.listen("start")
    w.relay.client_status(UTT, "listening", None)
    w.relay.cloud_partial(UTT, "open")
    w.relay.cloud_failed(UTT)
    w.relay.client_transcript(UTT, False, "open notes")  # captions come from the device again
    w.relay.client_status(UTT, "finishing", None)
    w.relay.client_transcript(UTT, True, "open notes")
    assert heard(w) == [(False, "open"), (False, "open notes"), (True, "open notes")]
    assert timers.pending == []


@pytest.mark.asyncio
async def test_not_wanted_means_no_stream_and_the_old_path() -> None:
    w, _timers, _eager = cloud_world(wanted=False)
    await w.listen("start")
    assert not w.relay.streams(UTT)
    w.relay.client_transcript(UTT, True, "hello there")
    assert heard(w) == [(True, "hello there")]
    w.relay.cloud_final(UTT, "ignored")
    assert heard(w) == [(True, "hello there")]


@pytest.mark.asyncio
async def test_cancel_without_a_final_closes_at_once() -> None:
    w, _timers, _eager = cloud_world()
    await w.listen("start")
    w.relay.client_status(UTT, "listening", None)
    w.relay.cloud_partial(UTT, "open")
    w.relay.client_status(UTT, "cancelled", None)
    assert w.states()[-1] == (UTT, "cancelled", None)
    await w.listen("start", utt=UTT2)
    assert w.relay.streams(UTT2)


@pytest.mark.asyncio
async def test_on_device_route_never_streams() -> None:
    w = World(route="on_device")
    w.relay.bind_cloud(lambda: True, eager=lambda _t: None, later=Timers().later)
    await w.listen("start")
    assert not w.relay.streams(UTT)


# --- security pass 2026-12-25 ---


def aborting_world() -> tuple[World, list[str]]:
    w = World(route="cloud")
    aborted: list[str] = []
    w.relay.bind_cloud(lambda: True, eager=lambda _t: None, later=Timers().later, abort=aborted.append)
    return w, aborted


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["cancelled", "stopped", "timed_out", "speech_failed", "audio_failed"])
async def test_a_non_commit_end_aborts_the_cloud_audio(state: str) -> None:  # H1
    w, aborted = aborting_world()
    await w.listen("start")
    w.relay.client_status(UTT, "listening", None)
    w.relay.client_status(UTT, state, None)
    assert aborted == [UTT]


@pytest.mark.asyncio
async def test_an_esc_aborts_at_once_and_a_finish_does_not() -> None:  # H1
    w, aborted = aborting_world()
    await w.listen("start")
    await w.listen("cancel")
    assert aborted == [UTT]
    w2, aborted2 = aborting_world()
    await w2.listen("start")
    w2.relay.client_status(UTT, "finishing", None)
    w2.relay.client_transcript(UTT, True, "open notes")
    w2.relay.client_status(UTT, "finished", None)
    assert aborted2 == []
