"""SpanRecorder: what code that records timing spans needs, as a pure Protocol (no I/O here).

`telemetry.TimingLog` satisfies it; tests pass in-memory fakes. Modules that may not import telemetry
(decide, plan.md 2.1) take a SpanRecorder instead. Fields are ids, names and numbers only (plan.md 4.4).

`CostCounts` (F116) is the `cost` span's payload: token counts and an integer micro-USD estimate, never text.
"""

import datetime
from dataclasses import dataclass
from typing import Protocol

from hc.core.ids import ActionId, AgentId, TurnId

COUNT_MAX = 10**9  # the same cap as telemetry.timing.COUNT_MAX (a test keeps them equal)
PRICE_MAX = 1000  # USD per 1M tokens: the top price a price table row may hold (F116)
COST_MUSD_MAX = 2 * COUNT_MAX * PRICE_MAX  # micro-USD = tokens x (USD per 1M tokens), so this bounds any turn


def _int(value: object, field: str, top: int) -> None:
    if type(value) is not int:
        raise TypeError(f"{field} must be an int")
    if not 0 <= value <= top:
        raise ValueError(f"{field} must be from 0 to {top}")


def _date(value: int) -> None:
    year, month, day = value // 10000, value // 100 % 100, value % 100
    if not 2000 <= year <= 9999:
        raise ValueError("prices_date must be a YYYYMMDD date")
    datetime.date(year, month, day)  # ValueError for a date that doesn't exist


@dataclass(frozen=True, slots=True, kw_only=True)
class CostCounts:
    """One turn's tokens and cost estimate. `cost_musd`/`prices_date` are None when there is no estimate (an
    unknown or local model): never 0 as a stand-in. `approx` means the tokens are estimated, not reported."""

    in_tokens: int
    out_tokens: int
    approx: bool
    cost_musd: int | None = None
    prices_date: int | None = None  # YYYYMMDD of the price table row used

    def __post_init__(self) -> None:
        _int(self.in_tokens, "in_tokens", COUNT_MAX)
        _int(self.out_tokens, "out_tokens", COUNT_MAX)
        if type(self.approx) is not bool:
            raise TypeError("approx must be a bool")
        if self.cost_musd is not None:
            _int(self.cost_musd, "cost_musd", COST_MUSD_MAX)
        if self.prices_date is not None:
            _int(self.prices_date, "prices_date", 99991231)
            _date(self.prices_date)

    def fields(self) -> dict[str, int | bool]:
        got: dict[str, int | bool] = {"in_tokens": self.in_tokens, "out_tokens": self.out_tokens,
                                      "approx": self.approx}  # fmt: skip
        if self.cost_musd is not None:
            got["cost_musd"] = self.cost_musd
        if self.prices_date is not None:
            got["prices_date"] = self.prices_date
        return got


class SpanRecorder(Protocol):
    def span(
        self,
        *,
        agent: AgentId,
        span: str,
        ms: float,
        turn: TurnId | None = None,
        step: int | None = None,
        action: ActionId | None = None,
        model: str | None = None,
        provider: str | None = None,
        app: str | None = None,
        outcome: str | None = None,
        prompt_chars: int | None = None,
        est_tokens: int | None = None,
        trimmed_rows: int | None = None,
        cost: CostCounts | None = None,
        focus_change: bool | None = None,
        apps: int | None = None,
        truncated: bool | None = None,
        from_app: str | None = None,
        stop: str | None = None,
    ) -> None: ...
