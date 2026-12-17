"""F116: estimates, rounding, per-agent scaling, labels and staleness (docs/sprints/F116.md + rev 2)."""

import datetime
import json
from decimal import Decimal
from typing import Any

import pytest

from hc.core.ids import AgentId
from hc.core.spans import COST_MUSD_MAX, COUNT_MAX
from hc.telemetry.cost import STALE_DAYS, CostMeter, Estimate, estimate, failed, money
from hc.telemetry.prices import PriceTable, load_prices
from hc.telemetry.usage import Usage

TODAY = datetime.date(2026, 12, 17)
A, B = AgentId("agt_a"), AgentId("agt_b")
MODEL_ID = "claude-sonnet-5-5"


def row(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"provider": "anthropic", "model": "claude-sonnet-5-5", "input": "2",
                            "output": "10",
                            "max_input_tokens": None, "valid_from": None, "valid_until": None,
                            "checked": "2026-12-17",
                            "source": "https://platform.claude.com/docs/en/about-claude/pricing"}  # fmt: skip
    base.update(kw)
    return base


def prices(*rows: dict[str, Any], today: datetime.date = TODAY) -> PriceTable:
    raw = json.dumps(
        {"about": "t", "currency": "USD", "unit": "per_1m_tokens", "rows": list(rows or [row()])}
    )
    got = load_prices(today, raw=raw)
    assert got.available
    return got


def est(usage: Usage, *, model: str = "claude-sonnet-5-5", provider: str = "anthropic", approx: bool = False,
        table: PriceTable | None = None, today: datetime.date = TODAY,
        custom_host: bool = False) -> Estimate:  # fmt: skip
    return estimate(
        table or prices(), provider, model, usage, approx=approx, today=today, custom_host=custom_host
    )


# --- feature test step 1: fake token counts x price table -> expected estimate ---------------------------


def test_fake_tokens_times_price_table() -> None:
    got = est(Usage(1234, 567))
    assert got.usd == Decimal("0.008138") and got.reason is None
    counts = got.counts()
    assert counts.cost_musd == 8138 and counts.prices_date == 20261217
    assert counts.in_tokens == 1234 and counts.out_tokens == 567 and counts.approx is False
    assert money(got.usd) == "~$0.008"


def test_sub_cent_rates() -> None:
    table = prices(row(model="claude-haiku-5-5", input="0.10", output="0.50", max_input_tokens=100000))
    small = est(Usage(800, 100), model="claude-haiku-5-5", table=table)
    assert small.usd == Decimal("0.00013") and small.counts().cost_musd == 130
    assert money(small.usd) == "< $0.001"
    exact = est(Usage(5000, 1000), model="claude-haiku-5-5", table=table)
    assert exact.usd == Decimal("0.001") and money(exact.usd) == "~$0.001"


def test_top_of_range_fits_the_span_bound() -> None:
    table = prices(row(input="1000", output="1000"))
    got = est(Usage(COUNT_MAX, COUNT_MAX), table=table)
    assert got.counts().cost_musd == COST_MUSD_MAX


def test_cost_musd_rounds_half_up() -> None:
    table = prices(row(input="0.000001", output="0.000001"))
    assert est(Usage(1, 0), table=table).counts().cost_musd == 0  # 0.000001 musd
    table = prices(row(input="0.5", output="0.5"))
    assert est(Usage(1, 0), table=table).counts().cost_musd == 1  # 0.5 musd -> 1


@pytest.mark.parametrize(
    ("usd", "shown"),
    [("0.0004999", "< $0.001"), ("0.0005", "~$0.001"), ("0.0164", "~$0.016"), ("0.0165", "~$0.017"),
     ("9.9994", "~$9.999"), ("9.9995", "~$10.00"), ("10", "~$10.00"), ("12.345", "~$12.35"),
     ("2000000", "~$2000000.00")],
)  # fmt: skip
def test_rounding(usd: str, shown: str) -> None:
    assert money(Decimal(usd)) == shown


# --- feature test step 3: unknown -> "unknown", never zero -----------------------------------------------


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"model": "claude-x"}, "unknown_model"),
        ({"provider": "openrouter", "model": "claude-sonnet-5-5"}, "unknown_model"),
        ({"provider": "ollama", "model": "llama3.2:3b"}, "local"),
        ({"provider": "vllm", "model": "m"}, "local"),
        ({"custom_host": True}, "custom_host"),
    ],
)
def test_no_estimate_reasons(kw: dict[str, Any], reason: str) -> None:
    got = est(Usage(100, 10), **kw)
    assert got.usd is None and got.reason == reason
    assert got.counts().cost_musd is None and got.counts().prices_date is None


def test_unknown_price_row_over_tier_and_window() -> None:
    table = prices(row(input="unknown", output="unknown"),
                   row(model="claude-haiku-5-5", input="0.10", output="0.50", max_input_tokens=100000),
                   row(model="w", valid_until="2026-12-31"),
                   row(model="w", valid_from="2027-01-01", input="4", output="20"),
                   row(model="later", valid_from="2027-02-01"))  # fmt: skip
    assert est(Usage(1, 1), table=table).reason == "unknown_price"
    assert est(Usage(100_000, 1), model="claude-haiku-5-5", table=table).reason is None
    assert est(Usage(100_001, 1), model="claude-haiku-5-5", table=table).reason == "over_tier"
    dec31 = est(Usage(10**6, 0), model="w", table=table, today=datetime.date(2026, 12, 31))
    jan1 = est(Usage(10**6, 0), model="w", table=table, today=datetime.date(2027, 1, 1))
    assert dec31.usd == Decimal(2) and jan1.usd == Decimal(4)
    assert est(Usage(1, 1), model="later", table=table).reason == "out_of_window"


def test_broken_table_is_table_unavailable() -> None:
    table = load_prices(TODAY, raw="{")
    got = est(Usage(1, 1), table=table)
    assert got.usd is None and got.reason == "table_unavailable"


# --- scaling: per agent and per session ---------------------------------------------------------------------


def test_one_agent_summary_says_estimate_and_date() -> None:
    meter = CostMeter(prices())
    meter.add(A, est(Usage(4000, 600)))  # 0.008 + 0.006 = 0.014
    meter.add(A, est(Usage(1000, 200)))  # 0.002 + 0.002 = 0.004
    line, note = meter.summary(TODAY)
    assert meter.total() == Decimal("0.018")
    assert line == "cost estimate (session): ~$0.018 · prices as of 2026-12-17 · tokens provider-reported"
    assert note is None


def test_two_agents_sum_with_breakdown() -> None:
    meter = CostMeter(prices())
    meter.add(A, est(Usage(5000, 600)))  # 0.016
    meter.add(B, est(Usage(2000, 500)))  # 0.009
    assert meter.per_agent() == {A: Decimal("0.016"), B: Decimal("0.009")}
    assert meter.total() == Decimal("0.025")
    line, _ = meter.summary(TODAY)
    assert line == ("cost estimate (session, 2 agents): ~$0.025 (agt_a ~$0.016, agt_b ~$0.009) · "
                    "prices as of 2026-12-17 · tokens provider-reported")  # fmt: skip


def test_approximate_tokens_are_labelled() -> None:
    meter = CostMeter(prices())
    meter.add(A, est(Usage(5000, 600), approx=True))
    line, _ = meter.summary(TODAY)
    assert line.endswith("· tokens approximate") and "estimate" in line


def test_one_unknown_agent_makes_the_total_unknown_with_priced_part() -> None:
    meter = CostMeter(prices())
    meter.add(A, est(Usage(5000, 600)))
    meter.add(B, est(Usage(10, 1), model="claude-x"))
    assert meter.total() is None
    line, _ = meter.summary(TODAY)
    assert line.startswith("cost estimate (session, 2 agents): unknown (priced part ~$0.016) — ")
    assert "no price for anthropic/claude-x in the price table of 2026-12-17" in line
    assert "$0 " not in line and "$0.000" not in line


@pytest.mark.parametrize(
    ("kw", "phrase"),
    [
        ({"model": "claude-x"}, "unknown — no price for anthropic/claude-x in the price table of 2026-12-17"),
        ({"custom_host": True}, "unknown — custom host (its price isn't in the table)"),
        ({"provider": "ollama", "model": "llama3.2:3b"}, "not estimated — local model"),
    ],
)
def test_unknown_and_local_lines_never_show_zero(kw: dict[str, Any], phrase: str) -> None:
    meter = CostMeter(prices())
    meter.add(A, est(Usage(10, 1), **kw))
    line, _ = meter.summary(TODAY)
    assert line == f"cost estimate (session): {phrase}"
    assert "$0" not in line


def test_every_variant_says_estimate() -> None:
    variants = [{}, {"approx": True}, {"model": "claude-x"}, {"provider": "ollama", "model": "m"},
                {"custom_host": True}]  # fmt: skip
    for kw in variants:
        meter = CostMeter(prices())
        meter.add(A, est(Usage(10, 1), **kw))
        assert "estimate" in meter.summary(TODAY)[0]
    empty = load_prices(TODAY, raw="x")
    meter = CostMeter(empty)
    meter.add(A, est(Usage(10, 1), table=empty))
    assert meter.summary(TODAY)[0] == "cost estimate (session): unknown — price table unavailable"


def test_model_names_are_escaped_in_the_line() -> None:
    meter = CostMeter(prices())
    meter.add(A, est(Usage(10, 1), model="m\x1b[31m"))
    assert "\x1b" not in meter.summary(TODAY)[0]


# --- staleness -------------------------------------------------------------------------------------------


def test_stale_note_after_n_days_once_per_session() -> None:
    assert STALE_DAYS == 30
    meter = CostMeter(prices())
    meter.add(A, est(Usage(10, 1)))
    assert meter.summary(TODAY + datetime.timedelta(days=30))[1] is None
    later = TODAY + datetime.timedelta(days=31)
    _, note = meter.summary(later)
    assert note == "note: the price table is from 2026-12-17 (31 days old); real prices may differ."
    assert meter.summary(later)[1] is None


def test_no_stale_note_without_a_priced_row() -> None:
    meter = CostMeter(prices())
    meter.add(A, est(Usage(10, 1), model="claude-x"))
    assert meter.summary(TODAY + datetime.timedelta(days=90))[1] is None


def test_oldest_row_date_is_shown() -> None:
    table = prices(row(), row(model="old", checked="2026-12-01"))
    meter = CostMeter(table)
    meter.add(A, est(Usage(10, 1), table=table))
    meter.add(B, est(Usage(10, 1), model="old", table=table))
    assert meter.summary(TODAY)[0].endswith("prices as of 2026-12-01 · tokens provider-reported")


def test_empty_meter_says_nothing_priced_yet() -> None:
    assert CostMeter(prices()).summary(TODAY)[0] == "cost estimate (session): no model calls yet"


def test_mixed_sources_say_approximate() -> None:
    meter = CostMeter(prices())
    meter.add(A, est(Usage(10, 1)))
    meter.add(A, est(Usage(10, 1), approx=True))
    assert meter.summary(TODAY)[0].endswith("· tokens approximate")


def test_failed_estimate_is_unknown() -> None:
    meter = CostMeter(prices())
    meter.add(A, est(Usage(5000, 600)))
    meter.add(A, failed("anthropic", MODEL_ID))
    assert meter.total() is None
    line, _ = meter.summary(TODAY)
    assert line == "cost estimate (session): unknown (priced part ~$0.016) — the estimate failed for a turn"


def test_openrouter_is_never_priced_even_with_a_planted_row() -> None:
    """Security LOW 4: OpenRouter's price depends on the upstream route."""
    planted = row(provider="openrouter", model="claude-sonnet-5-5")
    raw = json.dumps({"about": "t", "currency": "USD", "unit": "per_1m_tokens", "rows": [planted]})
    assert not load_prices(TODAY, raw=raw).available
    got = est(Usage(10, 1), provider="openrouter")
    assert got.usd is None and got.reason == "unknown_model"
