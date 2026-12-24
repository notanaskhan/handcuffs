"""F102 e2e_fake (contract § 5.1 step 1, Rev 2 R7/R8/R11b, Rev 3 S3): `hc session` with the real
BrainServer, a FakeChild that plays the client's push-to-talk side, and a route factory that builds a real
ClientPool over an in-process Unix-socket server (the F090/F139 pattern). The test plays the menu-bar app.

- `listen{start}` reaches the client; the pool's warm HEAD reaches the server before the client's final;
- the client's statuses and transcripts come back as `mic` / `heard`, in order, for that id only;
- nothing runs until the app sends a `task`: the brain never turns a transcript into a task;
- the task then takes the held (warmed) route: the factory is called once in total;
- the transcript never reaches stderr or the timing log;
- a press while a task runs opens the mic (F185); a non-on-device [stt] is refused with nothing built.
"""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from e2e.app_side import AppSide, task_id
from e2e.support import FakeSpawner, observation_for
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Stall, Text
from hc.providers.pool import ClientPool
from hc.providers.routing_config import parse_routing
from hc.session.planner_route import PlannerRoute
from unit.providers.pool_helpers import router, sse_reply, until
from unit.providers.uds_server import UDSServer

UTT = "utt_K3m9Q2x7Z1b5N8c4V6d0"
UTT2 = "utt_Z9y8X7w6V5u4T3s2R1q0"
CANARY = "CANARYVOICE_7d1e"
PLAN = [Text("tap e1\n"), Text("look\n"), Text('done "ok"\n')]  # one planned step, then done
PLANNER = {"provider": "ollama", "model": "m", "base_url": "http://localhost:11434/v1"}


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


def voice_child(log: list[str]) -> FakeSpawner:
    """A client that advertises listen_status and plays a push-to-talk utterance for `listen`."""

    async def run(child: Any) -> int | None:
        child.types = ("hello", "observe", "observation", "listen", "listen_status", "transcript")
        conn = await child.connect()
        while True:
            message = await conn.recv(timeout=120)
            child.requests.append(message)
            body = message["body"]
            if message["type"] == "observe":
                await conn.send(observation_for(message, "observation"))
            elif message["type"] == "listen" and body["op"] == "start":
                log.append("client:start")
                await conn.send(status(body["utterance_id"], "listening"))
                await conn.send(transcript(body["utterance_id"], False, "click"))
            elif message["type"] == "listen" and body["op"] == "end":
                log.append("client:final")
                await conn.send(status(body["utterance_id"], "finishing"))
                await conn.send(transcript(body["utterance_id"], True, f"click Increment {CANARY}"))
                await conn.send(status(body["utterance_id"], "finished"))

    return FakeSpawner(run)


def status(utt: str, state: str, reason: str | None = None) -> dict[str, Any]:
    return {"v": 1, "id": "msg_00aa" + state.replace("_", ""), "type": "listen_status",
            "agent": "agt_session", "ts_ns": 2,
            "body": {"utterance_id": utt, "state": state, "reason": reason, "echo": None}}  # fmt: skip


def transcript(utt: str, final: bool, text: str) -> dict[str, Any]:
    return {"v": 1, "id": "msg_00bbtranscript", "type": "transcript", "agent": "agt_session", "ts_ns": 3,
            "body": {"utterance_id": utt, "is_final": final, "text": text, "confidence_pct": None,
                     "audio_end_us": 10}}  # fmt: skip


class Factory:
    def __init__(self, server_path: str | None, provider: Any) -> None:
        self.server_path, self.provider = server_path, provider
        self.calls = 0
        self.routes: list[PlannerRoute] = []

    def __call__(self, settings: Any, clock: Any, cache_dir: Any, private: bool) -> PlannerRoute:
        assert private is False
        self.calls += 1
        pool = None
        if self.server_path is not None:
            pool = ClientPool(clock=FakeClock(), _uds=self.server_path)
            router(pool)  # registers the planner job's pooled client (pool-issued: new_client)
        route = PlannerRoute(provider=self.provider, model="fake-model", pool=pool)
        self.routes.append(route)
        return route


def stt(provider: str) -> Any:
    table: dict[str, Any] = {"provider": provider}
    if provider == "openai":
        table["model"] = "whisper-1"
    return lambda: parse_routing({"planner": PLANNER, "stt": table})


async def started(side: AppSide, cfg: Any) -> asyncio.Task[int]:
    from hc.cli.session_cmd import run_session

    task = asyncio.get_running_loop().create_task(run_session(cfg))
    await side.until("state", phase="ready")
    return task


@pytest.mark.asyncio
async def test_press_relays_warms_and_the_task_takes_the_warmed_route(
    short_tmp: Path, tmp_path: Path, client_bin: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    log: list[str] = []

    def respond(seen: Any) -> Any:
        log.append(f"server:{seen.method}")
        return sse_reply(seen)

    async with UDSServer(short_tmp / "s", respond) as server:
        side = AppSide()
        factory = Factory(str(server.path), FakeProvider(PLAN))
        spawn = voice_child(log)
        cfg = side.config(short_tmp, tmp_path, client_bin, spawn, route_factory=factory,
                          routing_loader=stt("on_device"))  # fmt: skip
        try:
            task = await started(side, cfg)
            side.send("listen", id=UTT, op="start", app="com.apple.Notes")
            assert (await side.until("mic"))["body"] == {"id": UTT, "state": "listening", "reason": None,
                                                         "echo": None}  # fmt: skip
            assert (await side.until("heard"))["body"] == {"id": UTT, "final": False, "text": "click"}
            await until(lambda: server.accepts == 1)
            side.send("listen", id=UTT, op="end", app=None)
            assert (await side.until("mic"))["body"]["state"] == "finishing"
            final = (await side.until("heard"))["body"]
            assert final == {"id": UTT, "final": True, "text": f"click Increment {CANARY}"}
            assert (await side.until("mic"))["body"]["state"] == "finished"
            assert log.index("server:HEAD") < log.index("client:final")  # warmed before the final (R7)
            assert [m["type"] for m in spawn.child.requests] == ["listen", "listen"]  # no observe: no turn
            assert factory.calls == 1
            side.send("task", text=final["text"], app="com.apple.Notes")
            result = await side.until("result", task=task_id(1))
            assert result["body"]["outcome"] == "done"
            assert factory.calls == 1  # the task took the held route
            assert server.accepts == 1  # the turn's FakeProvider never opened another connection
            side.send("bye")
            await asyncio.wait_for(task, 10)
            assert factory.routes[0].pool.closed  # closed at the task's end
            assert CANARY not in cfg.stderr.getvalue()
            out, err = capfd.readouterr()  # evaluator item 3: the process's own stdout/stderr too
            assert CANARY not in out and CANARY not in err
            for path in (tmp_path / "logs").rglob("*"):
                if path.is_file():
                    assert CANARY not in path.read_text(encoding="utf-8", errors="replace")
        finally:
            await side.close(cfg)


@pytest.mark.asyncio
async def test_a_task_while_the_mic_is_open_is_refused_busy_until_finishing(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:  # security LOW L2 (V14 brain side)
    side = AppSide()
    factory = Factory(None, FakeProvider(PLAN))
    spawn = voice_child([])
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, route_factory=factory,
                      routing_loader=stt("on_device"))  # fmt: skip
    try:
        task = await started(side, cfg)
        side.send("listen", id=UTT, op="start", app="com.apple.Notes")
        assert (await side.until("mic"))["body"]["state"] == "listening"
        side.send("task", text="Add bread", app="com.apple.Notes")
        refused = (await side.until("result", task=task_id(1)))["body"]
        assert (refused["outcome"], refused["reason"]) == ("failed", "busy")
        assert "observe" not in [m["type"] for m in spawn.child.requests]
        side.send("listen", id=UTT, op="end", app=None)
        assert (await side.until("mic"))["body"]["state"] == "finishing"
        final = (await side.until("heard", final=True))["body"]
        side.send("task", text=final["text"], app="com.apple.Notes")  # a final while finishing: allowed
        assert (await side.until("result", task=task_id(2)))["body"]["outcome"] == "done"
        side.send("bye")
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.asyncio
async def test_the_tree_end_closes_an_unused_warmed_route(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:  # evaluator item 3 (M12): `_end` awaits `tree.warm.aclose()`
    async with UDSServer(short_tmp / "s", sse_reply) as server:
        side = AppSide()
        factory = Factory(str(server.path), FakeProvider(PLAN))
        spawn = voice_child([])
        cfg = side.config(short_tmp, tmp_path, client_bin, spawn, route_factory=factory,
                          routing_loader=stt("on_device"))  # fmt: skip
        try:
            task = await started(side, cfg)
            side.send("listen", id=UTT, op="start", app="com.apple.Notes")
            assert (await side.until("mic"))["body"]["state"] == "listening"
            await until(lambda: server.accepts == 1)
            assert factory.calls == 1 and not factory.routes[0].pool.closed
            side.send("bye")  # no task ever takes it
            await asyncio.wait_for(task, 10)
            assert factory.routes[0].pool.closed
        finally:
            await side.close(cfg)


@pytest.mark.asyncio
async def test_a_press_while_a_task_runs_opens_the_mic(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:  # F185 (F102 R11b withdrawn; contract § 0.5, T-V2, M13): a press never cancels the task
    side = AppSide()
    factory = Factory(None, FakeProvider([Stall()]))
    spawn = voice_child([])
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, route_factory=factory,
                      routing_loader=stt("on_device"))  # fmt: skip
    try:
        task = await started(side, cfg)
        side.send("task", text="wait a while", app="com.apple.Notes")
        await side.until("state", phase="working")
        side.send("listen", id=UTT2, op="start", app="com.apple.Notes")
        assert (await side.until("mic"))["body"] == {"id": UTT2, "state": "listening", "reason": None,
                                                     "echo": None}  # fmt: skip
        assert "listen" in [m["type"] for m in spawn.child.requests]
        assert "task_cancel" not in [m["type"] for m in spawn.child.requests]  # the press cancels nothing
        side.send("bye")
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)


@pytest.mark.parametrize(
    ("provider", "reason"), [("openai", "stt_not_on_device"), (None, "routing_unavailable")]
)
@pytest.mark.asyncio
async def test_no_on_device_speech_is_refused_with_nothing_built(
    short_tmp: Path, tmp_path: Path, client_bin: Path, provider: str | None, reason: str
) -> None:  # Rev 3 S3, Rev 3.1
    def broken() -> Any:
        raise OSError("no routing.toml")

    side = AppSide()
    factory = Factory(None, FakeProvider(PLAN))
    spawn = voice_child([])
    loader = stt(provider) if provider else broken
    cfg = side.config(short_tmp, tmp_path, client_bin, spawn, route_factory=factory, routing_loader=loader)
    try:
        task = await started(side, cfg)
        side.send("listen", id=UTT, op="start", app="com.apple.Notes")
        assert (await side.until("mic"))["body"] == {"id": UTT, "state": "refused", "reason": reason,
                                                     "echo": None}  # fmt: skip
        assert factory.calls == 0 and spawn.child.requests == []
        side.send("task", text="Add bread", app="com.apple.Notes")  # the typed path is unchanged
        result = (await side.until("result", task=task_id(1)))["body"]
        assert result["outcome"] == "done", result["reason"]
        side.send("bye")
        await asyncio.wait_for(task, 10)
    finally:
        await side.close(cfg)
