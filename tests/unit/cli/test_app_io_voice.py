"""F102 AppIO voice lines (ADR 0043): `mic` and `heard` go out in FIFO order with the task lines; with an app
that doesn't read, partial `heard` lines beyond the limit are dropped and counted, but a `mic` or a final
`heard` is never dropped, and no write blocks the loop."""

import asyncio
from typing import Any

import pytest

from hc.app import voice_messages as vm
from hc.cli.app_io import PROGRESS_LIMIT
from unit.cli.test_app_io import Recorder, make, pair  # noqa: F401  (the fixture)
from unit.cli.test_app_io_fifo import fill, read_until

pytestmark = pytest.mark.timing  # a real socket, waited on with a loop-clock deadline

UTT = "utt_K3m9Q2x7Z1b5N8c4V6d0"


@pytest.mark.asyncio
async def test_mic_and_heard_keep_their_order(pair: Any) -> None:  # noqa: F811
    brain, app = pair
    io = make(brain, Recorder(), asyncio.get_running_loop())
    io.start()
    io.send_mic(vm.Mic(id=UTT, state="listening", reason=None))
    io.send_heard(vm.Heard(id=UTT, final=False, text="click"))
    io.send_heard(vm.Heard(id=UTT, final=True, text="click Increment"))
    io.send_mic(vm.Mic(id=UTT, state="finished", reason=None))
    io.send_ended("stopped")
    lines = await read_until(app, b'"ended"')
    assert [line.split(b'"type":"', 1)[1].split(b'"', 1)[0] for line in lines] == [
        b"mic", b"heard", b"heard", b"mic", b"ended"]  # fmt: skip


@pytest.mark.asyncio
async def test_partials_overflow_but_finals_and_mic_never(pair: Any) -> None:  # noqa: F811
    brain, app = pair
    io = make(brain, Recorder(), asyncio.get_running_loop())
    io.start()
    fill(brain)
    for n in range(PROGRESS_LIMIT + 10):
        io.send_heard(vm.Heard(id=UTT, final=False, text=f"p{n}"))
    io.send_heard(vm.Heard(id=UTT, final=True, text="final"))
    io.send_mic(vm.Mic(id=UTT, state="finished", reason=None))
    io.send_ended("quit")
    assert io.dropped >= 9  # one partial is already in flight when the socket fills
    lines = await read_until(app, b'"ended"')
    assert sum(b'"final":true' in line for line in lines) == 1
    assert sum(b'"state":"finished"' in line for line in lines) == 1


def test_bad_lines_are_refused_before_queueing() -> None:
    from hc.cli.app_io import AppIO

    io = AppIO.__new__(AppIO)
    with pytest.raises(ValueError):
        AppIO.send_mic(io, vm.Mic(id="utt_x", state="listening", reason=None))
    with pytest.raises(ValueError):
        AppIO.send_heard(io, vm.Heard(id=UTT, final=True, text="x" * 4001))
