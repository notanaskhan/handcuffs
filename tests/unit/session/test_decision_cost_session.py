"""F151: a session with a decisions route books every decisions-model call into its running estimate.

docs/sprints/F151.md sections 2, 3, 5 and 6. Offline: FakeProvider for planner and decisions (named
`anthropic`, priced by an injected table), the fake client link from run_support, in-memory spans.
"""

from collections.abc import AsyncGenerator
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.providers.base import Chunk, ProviderRequest
from hc.providers.fake import FakeProvider, Report, Text
from hc.session.decisions_wiring import DecisionRoute
from hc.session.session import Session
from hc.session.stop import StopSwitch
from hc.telemetry.cost import CostMeter
from hc.telemetry.usage import Usage
from unit.session.run_support import CANARY, NOTES, Spans, Turn, turn
from unit.session.test_decision_cost import MODEL, table

# ADR 0066: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


WHO = "[cli · Notes]"
LINE = "keys cmd+q\n"  # F187: a one-tap action (always_confirm.quit); only these reach the model


def session(decisions: Any = None, spans: Spans | None = None, custom_host: bool = False,
            model: str = MODEL) -> Session:  # fmt: skip
    route = None if decisions is None else DecisionRoute(decisions, model, custom_host=custom_host)
    sink: list[str] = []
    s = Session(target=NOTES, self_bundle_ids=frozenset(), emit=sink.append, clock=FakeClock(),
                ui_language="en", stop=StopSwitch(), decisions=route, timing=spans)  # fmt: skip
    s.printed = sink  # type: ignore[attr-defined]
    s.cost = CostMeter(table())
    return s


def decider(*steps: Any) -> FakeProvider:
    return FakeProvider(steps or (Text("no_risk"), Report(Usage(100, 2))), name="anthropic")


async def run(decisions: Any = None, *, task: str = "Add bread to the note", **kw: Any) -> Turn:
    spans = Spans()
    s = session(decisions, spans, **kw)
    planner = FakeProvider([Text(LINE), Report(Usage(1234, 567))], name="anthropic")
    return await turn(planner, session=s, model=MODEL, spans=spans, task=task)


def rows(t: Turn, name: str) -> list[dict[str, Any]]:
    return [r for r in t.spans.rows if r["span"] == name]


def cost_line(t: Turn) -> str:
    (line,) = [x for x in t.out if "cost estimate" in x]
    return line


@pytest.mark.asyncio
async def test_a_routed_turn_includes_decisions_in_the_printed_estimate() -> None:
    t = await run(decider(), task=f"Add bread {CANARY}")
    assert t.code == 0, t.text()
    (risk,) = rows(t, "decision")
    (span,) = rows(t, "decision_cost")
    assert span["cost"].cost_musd == 220 and span["action"] == risk["action"]
    assert span["agent"] == t.session.agent.id and span["app"] == "com.apple.Notes"
    assert cost_line(t) == (f"{WHO} cost estimate (session): ~$0.008 (planner ~$0.008, decisions < $0.001)"
                            " · prices as of 2025-12-01 · tokens provider-reported")  # fmt: skip
    assert CANARY not in repr(t.spans.rows) and CANARY not in cost_line(t)


@pytest.mark.asyncio
async def test_without_a_decisions_route_nothing_changes() -> None:
    t = await run(None)
    assert rows(t, "decision_cost") == [] and t.session.decision_calls.pending == []
    assert cost_line(t) == (
        f"{WHO} cost estimate (session): ~$0.008 · prices as of 2025-12-01 · tokens provider-reported"
    )


@pytest.mark.asyncio
async def test_a_custom_host_decisions_route_is_never_priced() -> None:
    t = await run(decider(), custom_host=True)
    assert cost_line(t) == (f"{WHO} cost estimate (session): unknown (priced part ~$0.008) — decisions: "
                            "custom host (its price isn't in the table)")  # fmt: skip
    assert "cost_musd" not in rows(t, "decision_cost")[0]["cost"].fields()


@pytest.mark.asyncio
async def test_unknown_decisions_model_stays_unknown() -> None:
    t = await run(decider(), model="claude-x")
    assert cost_line(t) == (f"{WHO} cost estimate (session): unknown (priced part ~$0.008) — decisions: "
                            "no price for anthropic/claude-x in the price table of 2025-12-01")  # fmt: skip


class Watching:
    """A decisions provider that checks, while the gate waits on it, that nothing was booked yet."""

    name = "anthropic"

    def __init__(self) -> None:
        self.session: Session | None = None
        self.seen: list[tuple[dict[str, Any], int]] = []

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        assert self.session is not None
        spans = self.session._timing  # type: ignore[attr-defined]
        self.seen.append((self.session.cost.per_job(),
                          sum(1 for r in spans.rows if r["span"] == "decision_cost")))  # fmt: skip
        yield Chunk(0, "no_risk")
        yield Chunk(1, "", usage=Usage(100, 2))


@pytest.mark.asyncio
async def test_nothing_is_booked_on_the_gate_path(monkeypatch: pytest.MonkeyPatch) -> None:
    watching, spans = Watching(), Spans()
    s = session(watching, spans)
    watching.session = s
    after_submit: list[tuple[dict[str, Any], int]] = []
    real = Session.submit

    async def submit(self: Session, action: Any) -> Any:
        got = await real(self, action)
        booked = sum(1 for r in spans.rows if r["span"] == "decision_cost")
        after_submit.append((dict(self.cost.per_job()), booked))
        return got

    monkeypatch.setattr(Session, "submit", submit)
    t = await turn(FakeProvider([Text(LINE), Report(Usage(1234, 567))], name="anthropic"), session=s,
                   model=MODEL, spans=spans)  # fmt: skip
    assert t.code == 0, t.text()
    assert all("decisions" not in jobs and n == 0 for jobs, n in watching.seen) and watching.seen
    assert after_submit and all("decisions" not in jobs and n == 0 for jobs, n in after_submit)
    assert len(rows(t, "decision_cost")) == 1


@pytest.mark.asyncio
async def test_end_turn_and_aclose_flush_and_a_second_flush_changes_nothing() -> None:
    spans = Spans()
    s = session(decider(), spans)
    t = await turn(FakeProvider([Text(LINE)], name="anthropic"), session=s, model=MODEL, spans=spans)
    before = (s.cost.per_job(), len(spans.rows))
    s.flush_costs()
    s.end_turn()
    await s.aclose()
    assert (s.cost.per_job(), len(spans.rows)) == before and len(rows(t, "decision_cost")) == 1


@pytest.mark.asyncio
async def test_a_broken_flush_never_breaks_the_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.session import decision_cost

    def boom(*a: Any, **k: Any) -> None:
        raise RuntimeError("flush broke")

    clean = await run(decider())
    monkeypatch.setattr(decision_cost, "flush", boom)
    broken = await run(decider())
    assert broken.code == clean.code == 0
    strip = [x for x in clean.out if "cost estimate" not in x and not x.startswith("{")]
    assert [x for x in broken.out if "cost estimate" not in x and not x.startswith("{")] == strip
    assert broken.err == clean.err
    assert [e.get("outcome") for e in broken.events] == [e.get("outcome") for e in clean.events]
