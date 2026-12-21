"""F151 section 6: recording decisions-model calls never changes a gate decision or a check result.

F092's 12 risk cases (tests/unit/safety/test_risk_model.py CASES) under every ModelDecider behaviour, each
run with no sink, a recording sink and a raising sink: outcomes, rules, reasons and spans are identical.
"""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from hc.decide.calls import DecisionCall
from hc.decide.from_action import ScreenChange, Verify
from hc.providers.fake import Fail, Text
from unit.decide.check_support import (
    UNSURE_QUESTIONS,
    VALID_DEFINITE,
    CountingProvider,
    addressed_q,
    answering,
    checks,
    stale_q,
    step_q,
)
from unit.decide.support import Spans
from unit.safety.test_risk_model import CASES, decide_all

PROVIDERS: dict[str, Callable[[], CountingProvider]] = {
    "no_risk": lambda: answering("no_risk"),
    "ask": lambda: answering("ask"),
    "deny": lambda: answering("deny"),
    "maybe": lambda: answering("maybe"),
    "long": lambda: answering("x" * 40),
    "provider_down": lambda: CountingProvider([]),
    "fails": lambda: CountingProvider([Fail("down")]),
}


def raising(call: DecisionCall) -> None:
    raise RuntimeError("cost sink broke")


def sinks() -> dict[str, Any]:
    kept: list[DecisionCall] = []
    return {"none": None, "recording": kept.append, "raising": raising}


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("behaviour", sorted(PROVIDERS))
def test_gate_decisions_are_identical_with_any_sink(case: str, behaviour: str) -> None:
    seen = []
    for sink in sinks().values():
        spans = Spans()
        d = decide_all(CASES[case](), checks(PROVIDERS[behaviour](), spans=spans, on_call=sink))
        seen.append((d.outcome, d.would, d.rule_ids, d.reasons,
                     [(c["span"], c.get("outcome")) for c in spans.calls]))  # fmt: skip
    assert seen[0] == seen[1] == seen[2], (case, behaviour)


@pytest.mark.parametrize("name", sorted(UNSURE_QUESTIONS))
def test_other_checks_are_identical_with_any_sink(name: str) -> None:
    results = []
    for answer in (*VALID_DEFINITE[name], "unsure", "garbage"):
        for sink in sinks().values():
            chk = checks(answering(answer), on_call=sink)
            got = asyncio.run(getattr(chk, name)(UNSURE_QUESTIONS[name]()))
            results.append((answer, got.answer, got.source))
    for i in range(0, len(results), 3):
        assert results[i] == results[i + 1] == results[i + 2]


def test_sure_heuristics_and_skipped_risk_checks_record_nothing() -> None:
    kept: list[DecisionCall] = []
    provider = answering("unsure")
    chk = checks(provider, on_call=kept.append)
    sure = [
        chk.addressed(addressed_q(ptt=True)),
        chk.step_done(step_q(Verify.VERIFIED)),
        chk.plan_stale(stale_q(ScreenChange(same_gen=True))),
    ]
    for pending in sure:
        assert asyncio.run(pending).source == "heuristic"
    decide_all(CASES["unknown_ref"](), chk)  # denied before the risk stage: the model is never asked
    assert kept == [] and provider.calls == 0


def test_a_recording_sink_sees_one_call_per_model_request() -> None:
    kept: list[DecisionCall] = []
    provider = CountingProvider([Text("ask")])
    decide_all(CASES["send_button"](), checks(provider, on_call=kept.append))  # F187: one-tap actions only
    assert len(kept) == provider.calls == 1 and kept[0].done is True
