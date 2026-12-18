"""F036 test steps 3-4 with the REAL hc-client binary (offline, like test_session_end_real_client.py):
`HC_STOP_TAP=off` and `HC_OVERLAY=off` (no real tap, no window), fresh HOME and run dir, no observe
(no AX read). The client refuses `arm`
with `stop_tap_unhealthy` (its tap is absent), and an `act` while not armed gets `act_result refused
not_armed`. Nothing can be posted. The binary is built by `make test-brain` before pytest runs."""

import asyncio
import io
import json
from pathlib import Path
from typing import Any

import pytest

from e2e.support import FIXTURES
from e2e.test_session_end_real_client import APP, Spawned, client  # noqa: F401  (the fixture)
from hc.cli.link import Link, LinkConfig
from hc.core.clock import FakeClock
from hc.session.arming import ArmExchange, ArmOutcome
from hc.session.observe_once import OBSERVE_AGENT, Inbox, Outcome
from hc.session.router import Router
from hc.session.stop import StopSwitch, run_tracked
from hc.session.tap_watch import TapWatch
from hc.wire.codec import ActResult, Message, parse


@pytest.mark.asyncio
async def test_real_client_refuses_arm_and_act_while_not_armed(
    short_tmp: Path,
    tmp_path: Path,
    client: Path,  # noqa: F811
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    spawned = Spawned(tmp_path / "client-stderr.txt")
    switch, clock = StopSwitch(), FakeClock()
    tap = TapWatch(switch, live=lambda: False)
    exchange = ArmExchange(clock=clock, sleep=asyncio.sleep, stopped=switch.is_stopped)
    router = Router(Inbox(stopped=switch.is_stopped), switch, clock=clock, tap=tap, arming=exchange)
    results: list[ActResult] = []
    got_result = asyncio.Event()

    async def handle(message: Message) -> None:
        if isinstance(message, ActResult):
            results.append(message)
            got_result.set()
        await router.handle(message)

    cfg = LinkConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client, spawn=spawned,
                     clock=clock, base_env={"HOME": str(home)}, stdout=io.StringIO(), stderr=io.StringIO(),
                     hello_timeout_s=10.0)  # fmt: skip
    link = Link(cfg, APP, handle, switch, tap=tap, arming=exchange)
    outcomes: list[ArmOutcome] = []

    async def work(send: Any) -> Outcome:
        outcomes.append(await exchange.request(send, link.authed.result()))
        act = json.loads((FIXTURES / "act--press.json").read_text())
        act["agent"] = "agt_cli"
        message = parse(json.dumps(act))
        link.server.outbox.put(message)  # F049: the server writes only an outbox act (test-built here)
        await send(message)
        await asyncio.wait_for(got_result.wait(), 5)
        return Outcome(0)

    async def body(send: Any, lost: asyncio.Event, transport_ms: float) -> Outcome:
        router.bind(send, link.timing)
        return await run_tracked(switch, OBSERVE_AGENT.id, work(send))

    outcome = await asyncio.wait_for(link.main(body), 30)
    assert outcome.code == 0, spawned.stderr.read_text() if spawned.stderr.exists() else ""
    # not_trusted when this host hasn't granted the client Accessibility (checked first), else the absent tap
    assert outcomes in ([ArmOutcome(False, "stop_tap_unhealthy")], [ArmOutcome(False, "not_trusted")])
    assert [(r.body.action_id, r.body.status, r.body.reason) for r in results] == [
        ("act_1", "refused", "not_armed")]  # fmt: skip
    assert spawned.children[0].returncode == 0
