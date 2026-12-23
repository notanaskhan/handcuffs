"""Live harness: the log slice, cost, time to first action, the budget stop and the root-cause classifier."""

import json
from typing import Any

import pytest

from unit.live.support import FakeEnv

from hclive import logs  # isort: skip
from hclive.budget import Budget  # isort: skip
from hclive.classify import Facts, classify  # isort: skip


def jl(*rows: dict[str, Any]) -> bytes:
    return b"".join(json.dumps(r).encode() + b"\n" for r in rows)


def test_sizes_and_read_since() -> None:
    files = {
        "timing-20261223.jsonl": b"old\n" + jl({"agent": "agt_cli", "span": "observe", "ts_ns": 5}),
        "steps-20261223.jsonl": jl({"agent": "agt_cli", "kind": "step", "ts_ns": 7}),
    }

    def handler(argv: list[str], stdin: str) -> str | None:
        if argv[0] == "/usr/bin/find":
            return "\n".join(f"{len(v)} /h/L/{k}" for k, v in files.items()) + "\n12 /h/L/other.jsonl"
        if argv[0] == "/usr/bin/tail":
            start = int(argv[2].lstrip("+")) - 1
            return files[argv[3].rsplit("/", 1)[-1]][start:].decode()
        return None

    env = FakeEnv(handler)
    assert logs.sizes(env, "/h/L") == {k: len(v) for k, v in files.items()}
    got = logs.read_since(env, "/h/L", {"timing-20261223.jsonl": 4})
    found = logs.Slice.of(got)
    assert [r["span"] for r in found.spans] == ["observe"] and len(found.steps) == 1
    assert logs.read_since(env, "/h/L", logs.sizes(env, "/h/L")) == {}


def test_slice_keeps_only_the_cli_agent() -> None:
    raw = (
        jl({"agent": "agt_cli", "span": "a", "ts_ns": 2}, {"agent": "agt_atlas", "span": "b", "ts_ns": 1})
        + b"{x\n"
    )
    assert [r["span"] for r in logs.Slice.of({"timing-1.jsonl": raw}).spans] == ["a"]


def test_cost_sums_priced_and_falls_back_high() -> None:
    spans = [
        {"span": "cost", "in_tokens": 1000, "out_tokens": 100, "cost_musd": 4500},
        {"span": "decision_cost", "in_tokens": 10, "out_tokens": 1, "cost_musd": 50},
        {"span": "observe", "ms": 3},
    ]
    got = logs.cost(spans)
    assert (got.usd, got.in_tokens, got.out_tokens, got.estimated) == (0.00455, 1010, 101, False)
    unpriced = logs.cost([{"span": "cost", "in_tokens": 1_000_000, "out_tokens": 0}])
    assert unpriced.estimated and unpriced.usd == 15.0


def test_first_action_ms() -> None:
    found = logs.Slice(
        steps=[{"kind": "step", "event": "acting", "ts_ns": 3_500_000_000}],
        spans=[{"span": "transport", "ts_ns": 1_000_000_000}, {"span": "dispatch", "ts_ns": 3_000_000_000}],
    )
    assert logs.first_action_ms(found) == 2000.0
    assert logs.first_action_ms(logs.Slice(spans=[{"span": "observe", "ts_ns": 1}])) is None


def test_budget_stops_before_exceeding() -> None:
    b = Budget(limit_usd=3.0, reserve_usd=1.0)
    assert b.can_start()
    b.add(1.6)  # dearest run so far is now 1.6: 3.2 > 3.0
    assert b.can_start() is False and b.stopped is not None and "$3.00" in b.stopped
    live = Budget(limit_usd=3.0, reserve_usd=0.5)
    assert live.over(2.99) is False and live.over(3.0) is True
    assert live.can_start() is False  # once stopped, stays stopped
    with pytest.raises(ValueError):
        Budget(limit_usd=0)


def facts(**kw: Any) -> Facts:
    base: dict[str, Any] = {
        "setup_ok": True,
        "exit_code": 0,
        "timed_out": False,
        "stderr": "",
        "steps": [],
        "check_status": ["fail"],
    }
    base.update(kw)
    return Facts(**base)


def step(**kw: Any) -> dict[str, Any]:
    return {"kind": "step", "step": 1, "verb": "tap", **kw}


@pytest.mark.parametrize(
    ("kw", "cause"),
    [
        ({"setup_ok": False}, "environment"),
        ({"check_status": ["error"]}, "environment"),
        ({"exit_code": 8}, "environment"),
        ({"exit_code": 18}, "environment"),
        ({"stderr": "hc: the client didn't confirm Live in time. Rehearsing instead."}, "environment"),
        ({"budget_stopped": True}, "environment"),
        ({"timed_out": True, "exit_code": 130}, "timing"),
        ({"steps": [step(gate="deny", rules=["hard_deny.pay"])]}, "gate"),
        ({"steps": [step(event="denied")]}, "gate"),
        ({"steps": [step(gate="confirm_must", status="no_answer")]}, "gate"),
        ({"steps": [step(status="failed", reason="unsupported")]}, "action"),
        ({"steps": [step(status="failed", reason="no_effect")]}, "action"),
        ({"steps": [step(status="failed", reason="mismatch")]}, "grounding"),
        ({"steps": [step(status="refused", reason="wrong_app")]}, "grounding"),
        ({"exit_code": 17}, "grounding"),
        ({"steps": [{"kind": "end", "end": "no_progress"}]}, "planning"),
        ({"steps": [{"kind": "end", "end": "capped"}]}, "planning"),
        ({"exit_code": 11}, "planning"),
        ({"steps": [step(status="verified"), {"kind": "end", "end": "done"}]}, "perception"),
        ({"steps": [{"kind": "replan", "why": "stale"}]}, "perception"),
        ({"check_status": ["pass"]}, "unknown"),
    ],
)
def test_classify(kw: dict[str, Any], cause: str) -> None:
    assert classify(facts(**kw)).cause == cause


def test_gate_names_the_rule() -> None:
    why = classify(facts(steps=[step(gate="deny", rules=["hard_deny.pay"])])).why
    assert "hard_deny.pay" in why and "tap" in why
