"""Running cost estimate per session (F116, docs/sprints/F116.md rev 2; ADR 0014).

`estimate` prices one model call from the dated table: exact Decimal arithmetic, USD = tokens x (USD per 1M
tokens) / 1e6, so micro-USD is exactly tokens x price. No estimate (None, with a reason code) for a custom
host, a local model, a broken table, a model not in the table, an "unknown" row, a prompt past the row's
tier or a row outside its valid dates: never $0 as a stand-in.

`CostMeter` sums the estimates per agent; the session total is the sum over agents, known only when every
call of every agent was priced. Its summary line always says "estimate" and, when a row was used, the oldest
`checked` date of those rows; a table older than STALE_DAYS adds a note once per session.

F151: each call is booked under a job (JOBS: the planner, or the decisions model). A session with any
non-planner job adds a per-job breakdown to a priced line; a planner-only session prints the F116 line. An
unknown line shows no breakdown, only the priced part and the first reason: planner reasons first, then the
decisions ones prefixed "decisions: ", each in F116's order (by agent first seen, then call order).
"""

import datetime
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from hc.core.clock import Clock, SystemClock
from hc.core.ids import AgentId
from hc.core.printable import safe_text
from hc.core.spans import CostCounts
from hc.telemetry.prices import LOCAL_PROVIDERS, PriceRow, PriceTable, load_prices
from hc.telemetry.usage import Usage

STALE_DAYS = 30
JOBS = ("planner", "decisions")
MILLION = Decimal(1_000_000)
_THOUSANDTH, _CENT, _TEN = Decimal("0.001"), Decimal("0.01"), Decimal(10)


@dataclass(frozen=True, slots=True)
class Estimate:
    provider: str
    model: str
    usage: Usage
    approx: bool
    usd: Decimal | None = None
    row: PriceRow | None = None
    reason: str | None = None  # set exactly when usd is None
    table_date: datetime.date | None = None

    def counts(self) -> CostCounts:
        musd = prices_date = None
        if self.usd is not None and self.row is not None:
            musd = int((self.usd * MILLION).to_integral_value(ROUND_HALF_UP))
            prices_date = int(self.row.checked.strftime("%Y%m%d"))
        return CostCounts(in_tokens=self.usage.input_tokens, out_tokens=self.usage.output_tokens,
                          approx=self.approx, cost_musd=musd, prices_date=prices_date)  # fmt: skip


def estimate(table: PriceTable, provider: str, model: str, usage: Usage, *, approx: bool,
             today: datetime.date,
             custom_host: bool = False) -> Estimate:  # fmt: skip
    def none(reason: str) -> Estimate:
        return Estimate(provider, model, usage, approx, reason=reason, table_date=table.date)

    if custom_host:
        return none("custom_host")
    if provider in LOCAL_PROVIDERS:
        return none("local")
    if not table.available:
        return none("table_unavailable")
    rows = table.rows_for(provider, model)
    if not rows:
        return none("unknown_model")
    current = [row for row in rows if row.applies(today)]
    if not current:
        return none("out_of_window")
    (row,) = current  # the loader refuses overlapping windows
    if row.input is None or row.output is None:
        return none("unknown_price")
    if row.max_input_tokens is not None and usage.input_tokens > row.max_input_tokens:
        return none("over_tier")
    usd = (usage.input_tokens * row.input + usage.output_tokens * row.output) / MILLION
    return Estimate(provider, model, usage, approx, usd=usd, row=row, table_date=table.date)


def unknown(provider: str, model: str, usage: Usage, reason: str) -> Estimate:
    """No estimate for this call, with a fixed reason (see `_phrase`); the session total becomes unknown."""
    return Estimate(provider, model, usage, True, reason=reason)


def failed(provider: str, model: str) -> Estimate:
    """A turn whose estimate couldn't be made: unknown, so the session total is never silently short. Its
    placeholder usage is never written to the timing log."""
    return unknown(provider, model, Usage(1, 0), "estimate_failed")


def money(usd: Decimal) -> str:
    """Half-up to $0.001 below $10, to $0.01 from $10; a positive amount that rounds to 0 is "< $0.001"."""
    if usd < _TEN:
        shown = usd.quantize(_THOUSANDTH, ROUND_HALF_UP)
        if shown < _TEN:
            return "< $0.001" if shown == 0 else f"~${shown}"
    return f"~${usd.quantize(_CENT, ROUND_HALF_UP)}"


@dataclass(slots=True)
class _Agent:
    usd: Decimal = Decimal(0)
    unpriced: list[tuple[str, Estimate]] = field(default_factory=list)  # (job, estimate)
    calls: int = 0


class CostMeter:
    """Per-agent and per-session totals. Agent ids flow through every call (CLAUDE.md)."""

    def __init__(self, prices: PriceTable) -> None:
        self.prices = prices
        self._agents: dict[AgentId, _Agent] = {}
        self._jobs: dict[str, _Agent] = {}
        self._oldest: datetime.date | None = None
        self._approx = False
        self._noted = False

    @classmethod
    def load(cls, clock: Clock | None) -> CostMeter:
        return cls(load_prices((clock or SystemClock()).today()))

    def add(self, agent: AgentId, got: Estimate, *, job: str = "planner") -> None:
        if not isinstance(agent, AgentId) or not isinstance(got, Estimate):
            raise TypeError("CostMeter.add needs an AgentId and an Estimate")
        if type(job) is not str or job not in JOBS:
            raise ValueError(f"job must be one of {JOBS}")
        slots = (self._agents.setdefault(agent, _Agent()), self._jobs.setdefault(job, _Agent()))
        self._approx = self._approx or got.approx
        for slot in slots:
            slot.calls += 1
            if got.usd is None or got.row is None:
                slot.unpriced.append((job, got))
            else:
                slot.usd += got.usd
        if got.usd is None or got.row is None:
            return
        if self._oldest is None or got.row.checked < self._oldest:
            self._oldest = got.row.checked

    def per_agent(self) -> dict[AgentId, Decimal | None]:
        return {agent: None if slot.unpriced else slot.usd for agent, slot in self._agents.items()}

    def per_job(self) -> dict[str, Decimal | None]:
        return {job: None if slot.unpriced else slot.usd for job, slot in self._jobs.items()}

    def total(self) -> Decimal | None:
        amounts = self.per_agent().values()
        if any(amount is None for amount in amounts):
            return None
        return sum((a for a in amounts if a is not None), Decimal(0))

    def summary(self, today: datetime.date) -> tuple[str, str | None]:
        """(the summary line, the stale-table note once per session or None)."""
        count = len(self._agents)
        head = "cost estimate (session)" if count <= 1 else f"cost estimate (session, {count} agents)"
        return f"{head}: {self._body()}", self._stale_note(today)

    def _body(self) -> str:
        if not self._agents:
            return "no model calls yet"
        total = self.total()
        if total is None:
            return self._unknown_body()
        body = money(total)
        groups = []
        if len(self._agents) > 1:
            groups.append(", ".join(f"{safe_text(str(a), 40)} {money(slot.usd)}"
                                    for a, slot in self._agents.items()))  # fmt: skip
        if set(self._jobs) != {"planner"}:
            jobs = [job for job in JOBS if job in self._jobs]
            groups.append(", ".join(f"{job} {money(self._jobs[job].usd)}" for job in jobs))
        if groups:
            body += " (" + "; ".join(groups) + ")"
        body += f" · prices as of {self._oldest}"
        return body + (" · tokens approximate" if self._approx else " · tokens provider-reported")

    def _unknown_body(self) -> str:
        unpriced = [(j, e) for job in JOBS for slot in self._agents.values() for j, e in slot.unpriced
                     if j == job]  # fmt: skip
        if all(e.reason == "local" for _, e in unpriced) and not self._priced_any():
            return "not estimated — local model"
        part = f" (priced part {money(self._priced_sum())})" if self._priced_any() else ""
        job, first = unpriced[0]
        prefix = "" if job == "planner" else f"{job}: "
        return f"unknown{part} — {prefix}{_phrase(first)}"

    def _priced_any(self) -> bool:
        return self._oldest is not None

    def _priced_sum(self) -> Decimal:
        return sum((slot.usd for slot in self._agents.values()), Decimal(0))

    def _stale_note(self, today: datetime.date) -> str | None:
        if self._noted or self._oldest is None:
            return None
        age = (today - self._oldest).days
        if age <= STALE_DAYS:
            return None
        self._noted = True
        return f"note: the price table is from {self._oldest} ({age} days old); real prices may differ."


def _phrase(got: Estimate) -> str:
    name = f"{safe_text(got.provider, 40)}/{safe_text(got.model, 100)}"
    table = f"the price table of {got.table_date}"
    return {
        "custom_host": "custom host (its price isn't in the table)",
        "local": "local model",
        "table_unavailable": "price table unavailable",
        "unknown_model": f"no price for {name} in {table}",
        "unknown_price": f"the price of {name} is marked unknown in {table}",
        "out_of_window": f"no current price for {name} in {table}",
        "over_tier": f"the prompt is past the priced tier for {name}",
        "estimate_failed": "the estimate failed for a turn",
        "maybe_unbilled": "the request may not have been billed",
        "decision_unfinished": "a decision call was still running",
        "too_many_pending": "too many decision calls to count",
    }.get(got.reason or "", "unknown reason")
