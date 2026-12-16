"""Clocks: monotonic ns for spans, local date for daily log rotation. FakeClock for tests and benchmarks."""

import datetime
import time
from typing import Protocol


class Clock(Protocol):
    def monotonic_ns(self) -> int: ...

    def today(self) -> datetime.date: ...


class SystemClock:
    def monotonic_ns(self) -> int:
        return time.monotonic_ns()

    def today(self) -> datetime.date:
        return datetime.date.today()


class FakeClock:
    """Deterministic clock: time only moves when advance() is called, and never backwards."""

    def __init__(
        self, start_ns: int = 1_000_000_000, date: datetime.date = datetime.date(2026, 1, 1)
    ) -> None:
        self._ns = start_ns
        self._date = date

    def monotonic_ns(self) -> int:
        return self._ns

    def today(self) -> datetime.date:
        return self._date

    def advance(self, ns: int) -> None:
        if not isinstance(ns, int) or isinstance(ns, bool) or ns < 0:
            raise ValueError("FakeClock only moves forward by a non-negative int of nanoseconds")
        self._ns += ns

    def set_date(self, date: datetime.date) -> None:
        if not isinstance(date, datetime.date):
            raise TypeError("set_date takes a datetime.date")
        self._date = date
