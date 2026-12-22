"""F034 e2e_fake: a wire `stop` from the (fake) client during `hc run` / `hc observe`, a lost client, a signal
racing a stop, and the S-7 latency over the real socket while a turn streams. Offline; nothing is posted."""

import asyncio
import io
import json
import os
import signal
import statistics
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeChild, FakeSpawner, fixture, forever, observation_for
from e2e.test_run_cli import THREE, Run, cleaned_up, run, spans
from hc.cli.observe_cmd import ObserveConfig, run_observe
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.base import Chunk, ProviderRequest
from hc.providers.fake import FakeProvider
from hc.session import observe_text
from hc.session import run_text as text
from hc.session import stop as stop_mod
from hc.session.run_once import RunSettings
from unit.session.run_support import element

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
HOSTS = frozenset({"com.apple.Terminal"})


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


class Streaming:
    """Yields one line, says so, then streams nothing more until cancelled; records its own close."""

    name = "fake"

    def __init__(self) -> None:
        self.streaming = asyncio.Event()
        self.closed = False

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            yield Chunk(0, 'say "one"')  # F066: no newline, so no line is complete (it would run at once)
            self.streaming.set()
            await asyncio.Event().wait()
        finally:
            self.closed = True


def stop_line(source: str = "gesture") -> dict[str, Any]:
    return fixture(f"stop--{source}")


Then = Callable[[FakeChild], Awaitable[int | None]]


def client(observation: Callable[[dict[str, Any]], dict[str, Any]], then: Then) -> Callable[[FakeChild], Any]:
    async def behaviour(child: FakeChild) -> int | None:
        request = await child.observe_request()
        assert child.conn is not None
        await child.conn.send(observation(request))
        return await then(child)

    return behaviour


def notes(request: dict[str, Any]) -> dict[str, Any]:
    return observation_for(request, "observation")


async def record_until_closed(child: FakeChild) -> None:
    assert child.conn is not None
    while True:
        try:
            child.requests.append(await child.conn.recv(timeout=10))
        except ValueError, TimeoutError, ConnectionError:
            return


async def run_with(short_tmp: Path, tmp_path: Path, client_path: Path, provider: Any,
                   behaviour: Callable[[FakeChild], Any], timeout: float = 20) -> Run:  # fmt: skip
    spawner = FakeSpawner(behaviour)
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_path,
                    spawn=spawner, clock=FakeClock(), base_env={"HOME": "/Users/nobody"},
                    stdout=io.StringIO(), stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False, provider=provider, model="fake-model",
                                         reply_grace_s=1.0))  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs("Say things", "Notes"), cfg), timeout)
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, spawner, cfg, [])


def types(child: FakeChild) -> list[str]:
    return [m.get("type", "?") for m in child.requests]


class OneThenMore:
    """F066 security L2: one complete line, then (once the test lets it) a second one; records its close."""

    name = "fake"

    def __init__(self) -> None:
        self.streaming = asyncio.Event()
        self.release = asyncio.Event()
        self.closed = False

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            yield Chunk(0, 'say "one"\n')
            self.streaming.set()
            await self.release.wait()
            yield Chunk(1, 'say "two"\n')
            await asyncio.Event().wait()
        finally:
            self.closed = True


@pytest.mark.asyncio
async def test_a_stop_after_one_line_ran_gives_no_event_for_line_2(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,
) -> None:
    """F066 security L2: streaming dispatch runs line 1 at once; the wire stop lands before line 2 exists, and
    line 2, released right after the stop, never gets an event."""
    provider = OneThenMore()

    async def then(child: FakeChild) -> None:
        await provider.streaming.wait()
        await asyncio.sleep(0.2)  # line 1 is planned by now
        assert child.conn is not None
        await child.conn.send(stop_line("gesture"))
        recording = asyncio.ensure_future(record_until_closed(child))  # the `stopped` reply is read meanwhile
        await asyncio.sleep(0.05)
        provider.release.set()
        await recording
        await forever()

    result = await run_with(short_tmp, tmp_path, client_bin, provider, client(notes, then))
    assert (result.code, result.err) == (15, text.STOPPED + "\n")
    records = [json.loads(line) for line in result.out.splitlines() if line.startswith("{")]
    assert [r.get("line_no") for r in records if r.get("event") in ("planned", "denied", "ready")] == [1]
    assert "two" not in result.out
    assert types(result.spawner.child) == ["observe", "stopped"]  # no act ever (Rehearsal)
    assert provider.closed
    cleaned_up(result)


@pytest.mark.asyncio
async def test_a_wire_stop_mid_turn_is_answered_stopped_and_the_run_exits_15(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,
) -> None:
    provider = Streaming()

    async def then(child: FakeChild) -> None:
        await provider.streaming.wait()
        assert child.conn is not None
        await child.conn.send(stop_line("gesture"))
        await record_until_closed(child)
        await forever()

    result = await run_with(short_tmp, tmp_path, client_bin, provider, client(notes, then))
    assert (result.code, result.err) == (15, text.STOPPED + "\n")
    child = result.spawner.child
    assert types(child) == ["observe", "stopped"]  # the reply, and no act ever
    stopped = child.requests[1]
    assert stopped["agent"] == "agt_session" and stopped["body"] == {"cancelled": 1}
    assert provider.closed and "planned:" not in result.out
    rows = [r for r in spans(tmp_path) if r["span"] == "stop"]
    assert [(r["agent"], r["app"], r["outcome"]) for r in rows] == [("agt_cli", "com.apple.Notes", "stopped")]
    cleaned_up(result)


@pytest.mark.asyncio
async def test_a_normal_run_writes_no_stop_span(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE))
    assert result.code == 0, result.err
    assert spans(tmp_path) and not [r for r in spans(tmp_path) if r["span"] == "stop"]


@pytest.mark.asyncio
async def test_a_lost_client_mid_turn_stops_every_agent_and_exits_6(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,
) -> None:
    provider = Streaming()

    async def then(child: FakeChild) -> None:
        await provider.streaming.wait()
        assert child.conn is not None
        child.conn.close()
        await forever()

    result = await run_with(short_tmp, tmp_path, client_bin, provider, client(notes, then))
    assert (result.code, result.err) == (6, observe_text.DISCONNECTED + "\n")
    assert provider.closed
    rows = [r for r in spans(tmp_path) if r["span"] == "stop"]
    assert [(r["agent"], r["app"]) for r in rows] == [("agt_cli", "com.apple.Notes")]
    cleaned_up(result)


@pytest.mark.asyncio
async def test_a_client_exiting_untrusted_mid_turn_still_says_grant_accessibility(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,
) -> None:
    """Rev 2 item 1: a peer_lost stop keeps the lost outcome, so Link's exit-3 path still works."""
    provider = Streaming()

    async def then(child: FakeChild) -> int:
        await provider.streaming.wait()
        return observe_text.CLIENT_NOT_TRUSTED

    result = await run_with(short_tmp, tmp_path, client_bin, provider, client(notes, then))
    assert (result.code, result.err) == (3, observe_text.GRANT_ACCESSIBILITY + "\n")
    assert provider.closed
    cleaned_up(result)


@pytest.mark.parametrize("signal_first", [True, False])
@pytest.mark.asyncio
async def test_sigint_racing_a_wire_stop_still_exits_130_and_cleans_up(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,
    signal_first: bool,
) -> None:
    provider = Streaming()

    async def then(child: FakeChild) -> None:
        await provider.streaming.wait()
        assert child.conn is not None
        if signal_first:
            os.kill(os.getpid(), signal.SIGINT)
            await child.conn.send(stop_line("button"))
        else:
            await child.conn.send(stop_line("button"))
            os.kill(os.getpid(), signal.SIGINT)
        await forever()

    original = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        result = await run_with(short_tmp, tmp_path, client_bin, provider, client(notes, then))
    finally:
        signal.signal(signal.SIGINT, original)
    assert (result.code, result.err) == (130, "hc: interrupted.\n")
    assert provider.closed and "planned:" not in result.out
    cleaned_up(result)


@pytest.mark.asyncio
async def test_hc_observe_answers_a_stop_and_exits_15(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    async def behaviour(child: FakeChild) -> None:
        await child.observe_request()
        assert child.conn is not None
        await child.conn.send(stop_line("button"))
        await record_until_closed(child)
        await forever()

    spawner = FakeSpawner(behaviour)
    cfg = ObserveConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_bin,
                        spawn=spawner, clock=FakeClock(), base_env={"HOME": "/Users/nobody"},
                        stdout=io.StringIO(), stderr=io.StringIO(), hello_timeout_s=2.0,
                        reply_grace_s=5.0)  # fmt: skip
    code = await asyncio.wait_for(run_observe("Notes", cfg), 20)
    assert code == 15 and cfg.stderr.getvalue() == text.STOPPED + "\n"  # type: ignore[attr-defined]
    assert types(spawner.child) == ["observe", "stopped"]


def big_observation(request: dict[str, Any]) -> dict[str, Any]:
    rows = [element(f"e{i}", "AXButton", f"Button {i}") for i in range(1, 401)]  # the schema's cap: 400
    return observation_for(request, "observation", elements=rows)


@pytest.mark.timing
@pytest.mark.asyncio
async def test_stop_latency_over_the_socket_while_a_turn_streams_a_400_row_table(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,
) -> None:
    """O1: wall time from the client's `stop` write to its `stopped` read, over the real socket, while the
    turn holds a 400-row table (the protocol's element cap) and the planner streams. Printed for the
    evidence (S-7: 30 ms); CI asserts a loose 200 ms so it never flakes."""
    provider = Streaming()
    took: list[float] = []

    async def then(child: FakeChild) -> None:
        await provider.streaming.wait()
        assert child.conn is not None
        start = time.perf_counter()
        await child.conn.send(stop_line("gesture"))
        reply = await child.conn.recv(timeout=5)
        took.append((time.perf_counter() - start) * 1000)
        child.requests.append(reply)
        await forever()

    result = await run_with(short_tmp, tmp_path, client_bin, provider, client(big_observation, then))
    assert result.code == 15 and types(result.spawner.child) == ["observe", "stopped"]
    print(f"F034 stop over the socket (400 rows, streaming): {statistics.median(took):.2f} ms")
    assert took and took[0] < 200
    assert json.dumps(result.spawner.child.requests[1]["body"]) == '{"cancelled": 1}'


def stop_then_record(provider: Streaming, payload: dict[str, Any]) -> Then:
    async def then(child: FakeChild) -> None:
        await provider.streaming.wait()
        assert child.conn is not None
        await child.conn.send(payload)
        await record_until_closed(child)
        await forever()

    return then


@pytest.mark.parametrize("source", ["peer_lost", "signal"])
@pytest.mark.asyncio
async def test_a_wire_stop_naming_a_brain_side_source_is_a_button_stop(
    short_tmp: Path, tmp_path: Path, client_bin: Path, source: str
) -> None:
    """Security review LOW (b): the client can't claim peer_lost (exit 6/3 paths) or signal (exit 130)."""
    provider = Streaming()
    then = stop_then_record(provider, stop_line(source.replace("_", "-")))
    result = await run_with(short_tmp, tmp_path, client_bin, provider, client(notes, then))
    assert (result.code, result.err) == (15, text.STOPPED + "\n")
    assert types(result.spawner.child) == ["observe", "stopped"]


@pytest.mark.asyncio
async def test_a_stop_line_that_fails_validation_still_stops_the_run(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    """Security review LOW (c): the kill switch never depends on the client getting the schema right."""
    provider = Streaming()
    bad = {**stop_line(), "body": {"source": "double_esc"}}
    result = await run_with(
        short_tmp, tmp_path, client_bin, provider, client(notes, stop_then_record(provider, bad))
    )
    assert (result.code, result.err) == (15, text.STOPPED + "\n")
    assert provider.closed and types(result.spawner.child) == ["observe", "stopped"]


@pytest.mark.timing
@pytest.mark.asyncio
async def test_a_raising_stop_still_cancels_the_run_on_ctrl_c(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review MEDIUM 3: the signal handler cancels the main task even if the stop raises, and a
    second Ctrl-C changes nothing."""
    provider = Streaming()

    def broken(self: Any, source: str) -> Any:
        raise RuntimeError("stop broke")

    monkeypatch.setattr(stop_mod.StopSwitch, "stop", broken)

    async def then(child: FakeChild) -> None:
        await provider.streaming.wait()
        os.kill(os.getpid(), signal.SIGINT)
        await asyncio.sleep(0)
        os.kill(os.getpid(), signal.SIGINT)
        await forever()

    original = signal.signal(signal.SIGINT, lambda *_: None)
    start = time.perf_counter()
    try:
        # The outer timeout would also end in 130 (its cancel looks like an interrupt): the time proves
        # that Ctrl-C itself ended the run.
        result = await run_with(short_tmp, tmp_path, client_bin, provider, client(notes, then), timeout=10)
    finally:
        signal.signal(signal.SIGINT, original)
    assert time.perf_counter() - start < 3
    assert (result.code, result.err) == (130, "hc: interrupted.\n")
    assert provider.closed
    cleaned_up(result)
