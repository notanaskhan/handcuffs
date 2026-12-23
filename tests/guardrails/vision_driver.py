"""vision-core: the action-path guardrail's computer-use driver (split from action_path_drivers.py for size).

The rig's spied session runs the real computer-use loop (`run_turn` with `acting = "vision"`) against the
fake client of tests/unit/cu (screen / hit_test answers) and a fake provider replaying three batches: a plain
button click (allowed: one input), a Send click (confirm_must: the wired card's Yes, one input through
`submit_confirmed`) and typing into a secure field (denied). The rig has no ActSender, so a ready input is
never written; every client message still goes to the checker.
"""

import asyncio
from types import SimpleNamespace
from typing import Any

from hc.core.clock import FakeClock
from hc.session.run_once import RunSettings, TurnIO, run_turn
from unit.cu.cu_support import CuLink, FakeCu, call, facts


async def play_vision(r: Any) -> Any:
    provider = FakeCu((call("left_click", coordinate=[10, 10]),),
                      (call("left_click", 2, coordinate=[20, 20]),),
                      (call("type", text="hunter2"),), "Done.")  # fmt: skip
    hits = [facts("AXButton", "Bold"), facts("AXButton", "Send"), facts("AXSecureTextField", "Password",
                                                                        secure=True)]  # fmt: skip
    link = CuLink(r.log.key, hits=hits)
    io = TurnIO(send=link.send, inbox=link.inbox, lost=link.lost, clock=FakeClock(), timing=None,
                out=r.session.printed.append, err=lambda _: None, confirm=r.live_confirm())  # fmt: skip
    settings = RunSettings(acting="vision", cu_provider=provider, loop=True)
    await asyncio.wait_for(run_turn(r.session, "Make it bold, then send", io, settings), 10)
    r.log.client = list(link.sent)
    if r.log.errors:
        raise r.log.errors[0]
    return SimpleNamespace(link=SimpleNamespace(types=lambda: [m.type for m in link.sent]))
