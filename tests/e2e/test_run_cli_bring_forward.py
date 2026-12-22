"""F053 e2e (contract § 3, feature steps 1-2; evaluator FAIL item 2): `hc run --live` with the real
BrainServer, a fake spawner, an in-process fake client and the confirm card on a real pseudo-terminal
(unit pty_support).

The fake client says `off_stage` for the turn's first observe and `ok` after, answers `bring_forward` ok and
`bring_back` restored, and answers every act verified. Offline; nothing is posted anywhere.
- step 1: the disclosure, then the result line, then the turn's `observed` line, in that order on stdout; the
  answer reaches the wait (Router `brings`), and the turn's end sends `bring_back`;
- step 2: `--ask-before-bring-forward` shows the card first: no bring_forward before the `y`;
- the overlay notice goes out only when the client's hello announces `overlay`.
"""

import asyncio
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeChild, FakeSpawner, forever, observation_for
from hc.cli.run_cmd import RunArgs, RunConfig, parse_args, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.session.run_once import RunSettings
from unit.session.pty_support import Pty, close_pty, open_pty

pytestmark = pytest.mark.asyncio
HOSTS = frozenset({"com.apple.Terminal"})
TYPES = ("hello", "observe", "observation", "arm", "disarm", "arm_result", "act", "act_result",
         "bring_forward", "bring_forward_done", "bring_back", "bring_back_done", "overlay")  # fmt: skip
PUT = [Text('put e7 "bread" at end\n')]


@dataclass
class Client:
    caps: tuple[str, ...] = ("stop_tap",)
    off_stage: int = 1  # how many observes say off_stage (a card's re-check observes once more)
    seen: list[dict[str, Any]] = field(default_factory=list)
    observes: int = 0

    def types(self) -> list[str]:
        return [m["type"] for m in self.seen]

    async def __call__(self, child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = self.caps, "ok", TYPES
        conn = await child.connect()
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:
                break
            self.seen.append(message)
            kind, agent = message["type"], message["agent"]
            if kind == "arm":
                await conn.send({"agent": "agt_session", "id": "msg_armresult0001", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": "armed",
                                                                "reason": None}})  # fmt: skip
            elif kind == "observe":
                reach = "off_stage" if self.observes < self.off_stage else "ok"
                body: dict[str, Any] = {"gen": 41 + self.observes, "reach": reach}
                if reach != "ok":
                    body.update(
                        elements=[], window=None, capability="ax_partial", app_language=None, walk_us=0
                    )
                self.observes += 1
                await conn.send(observation_for(message, "observation", **body))
            elif kind == "bring_forward":
                await conn.send({"agent": agent, "id": "msg_bfdone000001", "ts_ns": 1, "v": 1,
                                 "type": "bring_forward_done",
                                 "body": {"action_id": message["body"]["action_id"], "status": "ok",
                                          "reason": None, "home_bundle_id": "com.apple.Terminal",
                                          "reach_us": 240000, "return_us": 0}})  # fmt: skip
            elif kind == "bring_back":
                await conn.send({"agent": agent, "id": "msg_bbdone000001", "ts_ns": 1, "v": 1,
                                 "type": "bring_back_done",
                                 "body": {"action_id": message["body"]["action_id"], "status": "restored",
                                          "reason": None, "return_us": 31000}})  # fmt: skip
            elif kind == "act":
                await conn.send({"agent": agent, "id": "msg_actresult0001", "ts_ns": 1, "v": 1,
                                 "type": "act_result",
                                 "body": {"action_id": message["body"]["action_id"], "status": "verified",
                                          "reason": None, "ax_error": None, "readback": None, "act_us": 1200,
                                          "verify_us": 300, "range": None, "via": None}})  # fmt: skip
        await forever()
        return None


@dataclass
class Run:
    code: int
    out: str
    err: str
    client: Client
    screen: str


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


async def live(short_tmp: Path, tmp_path: Path, client_bin: Path, *, ask: bool = False,
               client: Client | None = None, answer: bytes | None = None) -> Run:  # fmt: skip
    fake = client or Client()
    pty: Pty = open_pty()
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_bin,
                    spawn=FakeSpawner(fake), clock=FakeClock(), base_env={"HOME": "/Users/nobody"},
                    stdout=io.StringIO(), stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False,
                                         provider=FakeProvider(PUT), model="fake-model", reply_grace_s=1.0),
                    read_phrase=lambda _: "accepted", prompter=pty.prompter(),
                    confirm_clock=pty.clock)  # fmt: skip
    task = asyncio.create_task(run_task(RunArgs("Add bread", "Notes", True, False, False, ask), cfg))
    try:
        if answer is not None:
            await pty.shown()
            assert "bring_forward" not in fake.types(), "the card comes before any bring_forward"
            pty.type(answer)
        code = await asyncio.wait_for(task, 15)
    finally:
        task.cancel()
        screen = pty.text()
        close_pty(pty)
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, fake, screen)


def index(out: str, start: str) -> int:
    return next(i for i, line in enumerate(out.splitlines()) if start in line)


async def test_live_off_stage_brings_forward(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    run = await live(short_tmp, tmp_path, client_bin)
    assert run.code == 0, run.err
    types = run.client.types()
    assert types.count("bring_forward") == 1 and types[-1] in ("bring_back", "disarm")
    assert "bring_back" in types and types.index("bring_back") < types.index("disarm")
    disclosure = index(run.out, "bringing Notes forward until this task is done")
    result = index(run.out, "brought Notes forward")
    observed = index(run.out, "observed")
    assert disclosure < result < observed
    assert "overlay" not in types  # the hello didn't announce `overlay`


async def test_overlay_notice_only_with_the_capability(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    run = await live(short_tmp, tmp_path, client_bin, client=Client(caps=("stop_tap", "overlay")))
    assert run.code == 0, run.err
    overlays = [m for m in run.client.seen if m["type"] == "overlay"]
    notices = [m["body"]["notice"] for m in overlays]
    shown = [i for i, notice in enumerate(notices) if notice]
    assert len(shown) == 1 and notices[shown[0] + 1] is None  # one notice, cleared by the next overlay
    # F069: the turn's first and last overlays hide the cursor (created hidden, hidden again at the end)
    assert overlays[0]["body"]["cursor"] is None and overlays[-1]["body"]["cursor"] is None


async def test_ask_before_bring_forward_shows_the_card_first(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    run = await live(short_tmp, tmp_path, client_bin, ask=True, answer=b"y\n", client=Client(off_stage=2))
    assert "bring forward" in run.screen
    assert run.client.types().count("bring_forward") == 1 and run.code == 0, run.err


async def test_ask_before_bring_forward_no_sends_nothing(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    run = await live(short_tmp, tmp_path, client_bin, ask=True, answer=b"n\n")
    assert "bring_forward" not in run.client.types() and "act" not in run.client.types()
    assert run.code == 4


def test_parse_args_takes_the_flag_once() -> None:
    args = parse_args(["Add bread", "--app", "Notes", "--ask-before-bring-forward"])
    assert args is not None and args.ask_before_bring_forward is True
    plain = parse_args(["Add bread", "--app", "Notes"])
    assert plain is not None and plain.ask_before_bring_forward is False
    assert parse_args(["Add bread", "--app", "Notes", "--ask-before-bring-forward",
                       "--ask-before-bring-forward"]) is None  # fmt: skip
