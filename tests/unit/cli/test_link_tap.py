"""F035 Rev 2 item 5: the hello's capabilities and the heartbeats feed the run's one TapWatch.

The real Link, BrainServer and Router with the e2e FakeChild (a fake spawner; nothing runs hc-client). Plus an
AST check that `hc run` and `hc observe` each build one TapWatch and hand the same one to the Router and the
Link."""

import ast
import asyncio
import io
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FakeChild, FakeSpawner, forever
from hc.cli.link import Link, LinkConfig
from hc.core.clock import FakeClock
from hc.session.observe_once import Inbox, Outcome
from hc.session.router import Router
from hc.session.stop import StopSwitch
from hc.session.tap_watch import NO_TAP, TAP_UNHEALTHY, TapWatch

HC = Path(__file__).parents[3] / "brain/hc"


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


def connects(capabilities: tuple[str, ...], tap: str | None) -> Any:
    async def run(child: FakeChild) -> int | None:
        child.capabilities, child.tap = capabilities, tap
        await child.connect()
        await forever()
        return None

    return run


async def linked(short_tmp: Path, client: Path, capabilities: tuple[str, ...], tap: str | None,
                 *, beat: bool) -> tuple[str | None, str | None]:  # fmt: skip
    """The watch's refusal right after the hello, and after the first heartbeat (if `beat`)."""
    switch = StopSwitch()
    watch = TapWatch(switch, live=lambda: False)
    router = Router(Inbox(stopped=switch.is_stopped), switch, clock=FakeClock(), tap=watch)
    cfg = LinkConfig(run_dir=short_tmp / "run", client=client, spawn=FakeSpawner(connects(capabilities, tap)),
                     clock=FakeClock(), base_env={"HOME": "/Users/nobody"}, stdout=io.StringIO(),
                     stderr=io.StringIO(), hello_timeout_s=2.0)  # fmt: skip
    link = Link(cfg, "com.apple.Notes", router.handle, switch, tap=watch)
    seen: list[str | None] = []

    async def body(send: Any, lost: asyncio.Event, ms: float) -> Outcome:
        seen.append(watch.refusal())
        if beat:
            async with asyncio.timeout(3):
                while watch.beats == 0:
                    await asyncio.sleep(0.01)
            seen.append(watch.refusal())
        return Outcome(0)

    await asyncio.wait_for(link.main(body), 10)
    assert not switch.stopped  # Rehearsal: tap health never stops
    return seen[0], seen[1] if beat else None


@pytest.mark.asyncio
async def test_a_hello_with_stop_tap_allows_arming(short_tmp: Path, client_bin: Path) -> None:
    after_hello, after_beat = await linked(short_tmp, client_bin, ("stop_tap",), "ok", beat=True)
    assert after_hello is None and after_beat is None


@pytest.mark.asyncio
async def test_a_hello_without_stop_tap_refuses_naming_both_permissions(short_tmp: Path,
                                                                        client_bin: Path) -> None:  # fmt: skip
    after_hello, _ = await linked(short_tmp, client_bin, (), "absent", beat=False)
    assert after_hello == NO_TAP
    assert "Input Monitoring" in NO_TAP and "Accessibility" in NO_TAP


@pytest.mark.asyncio
async def test_an_unhealthy_heartbeat_after_an_ok_hello_refuses(short_tmp: Path, client_bin: Path) -> None:
    after_hello, after_beat = await linked(short_tmp, client_bin, ("stop_tap",), "unhealthy", beat=True)
    assert after_hello is None and after_beat == TAP_UNHEALTHY


# --- the commands wire one watch into both ------------------------------------------------------------------


def _calls(tree: ast.AST, name: str) -> list[ast.Call]:
    def called(node: ast.Call) -> str:
        func = node.func
        return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""

    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and called(n) == name]


def _tap_arg(call: ast.Call) -> str | None:
    for keyword in call.keywords:
        if keyword.arg == "tap" and isinstance(keyword.value, ast.Name):
            return keyword.value.id
    return None


def wiring_problems(source: str) -> list[str]:
    tree = ast.parse(source)
    watches = _calls(tree, "TapWatch")
    routers, links = _calls(tree, "Router"), _calls(tree, "Link")
    problems = []
    if len(watches) != 1:
        problems.append(f"{len(watches)} TapWatch(...) calls, expected 1")
    names = {_tap_arg(c) for c in routers + links}
    if len(routers) != 1 or len(links) != 1 or len(names) != 1 or None in names:
        problems.append("Router(...) and Link(...) must both get the same tap=<the watch>")
    return problems


@pytest.mark.parametrize("command", ["cli/run_cmd.py", "cli/observe_cmd.py"])
def test_each_command_hands_one_watch_to_the_router_and_the_link(command: str) -> None:
    assert wiring_problems((HC / command).read_text(encoding="utf-8")) == []


def test_the_wiring_check_catches_a_missing_or_second_watch() -> None:
    assert wiring_problems("w = TapWatch(s)\nr = Router(i, s, tap=w)\nl = Link(c, a, h, s)\n") != []
    assert wiring_problems("w = TapWatch(s)\nv = TapWatch(s)\nr = Router(tap=w)\nl = Link(tap=v)\n") != []
    assert wiring_problems("w = TapWatch(s)\nr = Router(i, s, tap=w)\nl = Link(c, a, h, s, tap=w)\n") == []
