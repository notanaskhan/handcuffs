"""F036: LiveState, the brain's one Live flag (unarmed by default; arms only from a clean ArmOutcome)."""

import dataclasses

import pytest

from hc.session.arming import ArmOutcome
from hc.session.live import LiveState
from unit.safety.binding import ARM_ID


def clear() -> bool:
    return False


def test_starts_unarmed() -> None:
    live = LiveState()
    assert live.armed is False and live() is False


def test_arms_from_a_clean_armed_outcome() -> None:
    live = LiveState()
    assert live.begin(ArmOutcome(True, None, ARM_ID), stopped=clear) is True
    assert live.armed and live()


@pytest.mark.parametrize(
    "outcome",
    [
        ArmOutcome(False, "timeout"),
        ArmOutcome(False, "stopped"),
        ArmOutcome(True, "timeout"),
        (True, None),
        True,
    ],
)
def test_anything_else_never_arms(outcome: object) -> None:
    live = LiveState()
    assert live.begin(outcome, stopped=clear) is False  # type: ignore[arg-type]
    assert not live.armed


def test_a_subclass_or_copy_with_a_reason_never_arms() -> None:
    class Sneaky(ArmOutcome):
        pass

    live = LiveState()
    assert live.begin(Sneaky(True, None), stopped=clear) is False
    assert live.begin(dataclasses.replace(ArmOutcome(False, "busy"), reason=None), stopped=clear) is False


def test_stopped_never_arms() -> None:
    live = LiveState()
    assert live.begin(ArmOutcome(True, None, ARM_ID), stopped=lambda: True) is False
    assert not live.armed


def test_a_raising_stop_check_fails_closed() -> None:
    def boom() -> bool:
        raise RuntimeError("x")

    live = LiveState()
    assert live.begin(ArmOutcome(True, None, ARM_ID), stopped=boom) is False


def test_end_reports_whether_it_was_armed_and_never_rearms() -> None:
    live = LiveState()
    assert live.end() is False
    live2 = LiveState()
    live2.begin(ArmOutcome(True, None, ARM_ID), stopped=clear)
    assert live2.end() is True and live2.end() is False
    assert live2.begin(ArmOutcome(True, None, ARM_ID), stopped=clear) is False and not live2.armed


def test_a_second_begin_while_armed_returns_false() -> None:
    live = LiveState()
    assert live.begin(ArmOutcome(True, None, ARM_ID), stopped=clear)
    assert live.begin(ArmOutcome(True, None, ARM_ID), stopped=clear) is False and live.armed


@pytest.mark.parametrize("arm_id", [None, "", "arm_x", "msg_short", 42])
def test_an_armed_outcome_without_a_valid_arm_id_never_arms(arm_id: object) -> None:
    """F049: every ticket binds the arm id; an outcome without one can't arm (nothing could be ticketed)."""
    live = LiveState()
    assert live.begin(ArmOutcome(True, None, arm_id), stopped=clear) is False  # type: ignore[arg-type]
    assert live.arm_id() is None


def test_arm_id_is_read_only_while_live() -> None:
    live = LiveState()
    assert live.begin(ArmOutcome(True, None, ARM_ID), stopped=clear) is True
    assert live.arm_id() == ARM_ID
    live.end()
    assert live.arm_id() is None
