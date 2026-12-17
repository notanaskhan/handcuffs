"""F151: the cost meter per job (planner, decisions): breakdown and exact unknown strings (rev 2 item 1)."""

from decimal import Decimal

import pytest

from hc.telemetry.cost import JOBS, CostMeter, Estimate, unknown
from hc.telemetry.usage import Usage
from unit.telemetry.test_cost import TODAY, A, B, est, prices

PLANNER = Usage(1234, 567)  # $0.008138
DECIDE = Usage(100, 2)  # $0.00022
TABLE = "the price table of 2026-12-17"


def meter() -> CostMeter:
    return CostMeter(prices())


def line(m: CostMeter) -> str:
    return m.summary(TODAY)[0]


def local() -> Estimate:
    return est(PLANNER, provider="ollama", model="llama4")


def test_jobs_are_a_closed_set() -> None:
    assert JOBS == ("planner", "decisions")
    m = meter()
    with pytest.raises(ValueError):
        m.add(A, est(PLANNER), job="stt")
    with pytest.raises(ValueError):
        m.add(A, est(PLANNER), job=None)  # type: ignore[arg-type]


def test_planner_only_line_is_the_f116_line() -> None:
    m, plain = meter(), meter()
    m.add(A, est(PLANNER), job="planner")
    plain.add(A, est(PLANNER))
    assert (
        line(m)
        == line(plain)
        == ("cost estimate (session): ~$0.008 · prices as of 2026-12-17 · tokens provider-reported")
    )


def test_session_total_includes_decisions_with_a_per_job_breakdown() -> None:
    m = meter()
    m.add(A, est(PLANNER))
    m.add(A, est(DECIDE), job="decisions")
    m.add(A, est(DECIDE), job="decisions")
    assert m.total() == Decimal("0.008578")
    assert m.per_job() == {"planner": Decimal("0.008138"), "decisions": Decimal("0.00044")}
    assert line(m) == ("cost estimate (session): ~$0.009 (planner ~$0.008, decisions < $0.001)"
                       " · prices as of 2026-12-17 · tokens provider-reported")  # fmt: skip


def test_several_agents_and_jobs() -> None:
    m = meter()
    m.add(A, est(PLANNER))
    m.add(B, est(PLANNER))
    m.add(B, est(Usage(100_000, 1000)), job="decisions")  # $0.21
    assert line(m) == ("cost estimate (session, 2 agents): ~$0.226 (agt_a ~$0.008, agt_b ~$0.218;"
                       " planner ~$0.016, decisions ~$0.210) · prices as of 2026-12-17"
                       " · tokens provider-reported")  # fmt: skip


def test_approximate_decisions_mark_the_line_approximate() -> None:
    m = meter()
    m.add(A, est(PLANNER))
    m.add(A, est(DECIDE, approx=True), job="decisions")
    assert line(m).endswith(" · tokens approximate")


# --- rev 2 item 1: exact unknown strings --------------------------------------------------------------


def test_a_planner_priced_decisions_unknown() -> None:
    m = meter()
    m.add(A, est(PLANNER))
    m.add(A, est(DECIDE, model="claude-x"), job="decisions")
    assert line(m) == ("cost estimate (session): unknown (priced part ~$0.008) — decisions: no price for "
                       f"anthropic/claude-x in {TABLE}")  # fmt: skip


def test_b_planner_unknown_decisions_priced() -> None:
    m = meter()
    m.add(A, est(PLANNER, model="claude-x"))
    m.add(A, est(DECIDE), job="decisions")
    assert line(m) == ("cost estimate (session): unknown (priced part < $0.001) — no price for "
                       f"anthropic/claude-x in {TABLE}")  # fmt: skip


def test_c_both_unknown_planner_reason_first_even_when_later() -> None:
    m = meter()
    m.add(A, est(DECIDE, model="claude-y"), job="decisions")  # booked first, but planner reasons come first
    m.add(A, est(PLANNER, model="claude-x"))
    assert line(m) == f"cost estimate (session): unknown — no price for anthropic/claude-x in {TABLE}"


def test_d_several_agents_decisions_unknown() -> None:
    m = meter()
    m.add(A, est(PLANNER))
    m.add(B, est(PLANNER))
    m.add(B, est(DECIDE, model="claude-x"), job="decisions")
    assert line(m) == ("cost estimate (session, 2 agents): unknown (priced part ~$0.016) — decisions: "
                       f"no price for anthropic/claude-x in {TABLE}")  # fmt: skip


def test_decisions_reasons_in_call_order() -> None:
    m = meter()
    m.add(A, est(PLANNER))
    m.add(A, est(DECIDE, model="claude-x"), job="decisions")
    m.add(A, est(DECIDE, model="claude-y"), job="decisions")
    assert "decisions: no price for anthropic/claude-x" in line(m)


def test_planner_local_and_decisions_local() -> None:
    m = meter()
    m.add(A, local())
    m.add(A, est(DECIDE, provider="ollama", model="llama4"), job="decisions")
    assert line(m) == "cost estimate (session): not estimated — local model"


def test_planner_local_decisions_priced() -> None:
    m = meter()
    m.add(A, local())
    m.add(A, est(DECIDE), job="decisions")
    assert line(m) == "cost estimate (session): unknown (priced part < $0.001) — local model"


@pytest.mark.parametrize(
    ("reason", "phrase"),
    [("decision_unfinished", "a decision call was still running"),
     ("too_many_pending", "too many decision calls to count")],
)  # fmt: skip
def test_new_reason_phrases(reason: str, phrase: str) -> None:
    m = meter()
    m.add(A, unknown("anthropic", "claude-sonnet-5-5", DECIDE, reason), job="decisions")
    assert line(m) == f"cost estimate (session): unknown — decisions: {phrase}"
    assert "$0" not in line(m)


def test_unknown_decisions_never_show_zero() -> None:
    for kw in ({"model": "claude-x"}, {"custom_host": True}, {"provider": "ollama", "model": "m"}):
        m = meter()
        m.add(A, est(DECIDE, **kw), job="decisions")  # type: ignore[arg-type]
        assert "$0" not in line(m) and m.total() is None
