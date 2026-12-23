"""F069 (contract Rev 2 R2.13): every registered action path's act carries its character-cursor point.

Each F048 driver runs its path end to end (real gate, real resolver, real tickets). Every `ready` act it
produces must carry `Dispatched.cursor`, the centre of the target row's frame (the fixtures' rows sit at
(1, 1, 10, 10), so the centre is (6, 6)); `ActSender.deliver` then writes the overlay right before the act
(test_act_overlay_order.py). The bring-forward step itself has no act and no cursor of its own: its overlay
carries the agent's current state (overlay_send). A path added to PATHS without a cursor fails here.
"""

import pytest

from guardrails.action_path_drivers import DRIVERS, Case, play, ready, rig
from guardrails.action_paths import PATHS
from hc.act.dispatcher import Dispatched
from hc.wire.common import Point

CENTRE = Point(x=6, y=6)
UNDO_CENTRE = Point(x=1000, y=320)  # F063: the undo driver acts on protocol/fixtures observation e7
FIX = "Fix: every act reaches Session._deliver, which attaches the cursor (hc.session.cursor_target, F069)"
CASES = [
    pytest.param(name, case, id=f"{name}:{case.label}") for name, cases in DRIVERS.items() for case in cases
]


def test_every_registered_path_has_a_driver_here() -> None:
    assert {p.driver for p in PATHS} <= set(DRIVERS), FIX


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "case"), CASES)
async def test_every_act_carries_its_cursor(monkeypatch: pytest.MonkeyPatch, name: str, case: Case) -> None:
    r = rig(monkeypatch, case)
    await play(r)
    acts = [done for _, _, done in ready(r.log) if done.act is not None]
    if case.acts and not case.off_stage and not case.vision:  # vision-core: inputs glide to the hit-test's
        assert acts, f"{name}: the driver produced no act to check"  # screen point in hc.cu.send instead
    for done in acts:
        want = UNDO_CENTRE if name == "undo" else CENTRE  # F063: the fixture's e7 (700, 120, 600 x 400)
        assert done.cursor == want, f"{name}: an act without its cursor. {FIX}"
    brings = [done for _, _, done in ready(r.log) if done.bring is not None]
    assert all(done.cursor is None for done in brings)


def test_the_cursor_is_not_in_a_repr() -> None:
    done = Dispatched(None, "ready", cursor=Point(x=123456, y=654321))
    assert "123456" not in repr(done) and "654321" not in repr(done)
