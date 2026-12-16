"""F006: clocks (docs/sprints/F006.md rev 2)."""

import datetime

import pytest

from hc.core.clock import Clock, FakeClock, SystemClock


def test_both_clocks_satisfy_the_protocol() -> None:
    clocks: list[Clock] = [SystemClock(), FakeClock()]  # mypy checks the protocol here
    assert all(isinstance(c.monotonic_ns(), int) for c in clocks)


def test_system_clock_is_int_and_non_decreasing() -> None:
    clock = SystemClock()
    readings = [clock.monotonic_ns() for _ in range(1000)]
    assert all(type(r) is int for r in readings)
    assert readings == sorted(readings)
    assert isinstance(clock.today(), datetime.date)


@pytest.mark.parametrize("bad", [-1, True, 1.5])
def test_fake_clock_never_goes_backwards_or_takes_non_ints(bad: object) -> None:
    clock = FakeClock()
    with pytest.raises(ValueError):
        clock.advance(bad)  # type: ignore[arg-type]


def test_fake_date_and_time_move_independently() -> None:
    clock = FakeClock(start_ns=10, date=datetime.date(2026, 12, 16))
    clock.advance(5)
    assert (clock.monotonic_ns(), clock.today()) == (15, datetime.date(2026, 12, 16))
    clock.set_date(datetime.date(2026, 12, 17))
    assert (clock.monotonic_ns(), clock.today()) == (15, datetime.date(2026, 12, 17))
    with pytest.raises(TypeError):
        clock.set_date("2026-12-18")  # type: ignore[arg-type]
