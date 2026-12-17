"""F089: the latency probe and the slow-model warning (contract sections 2 and 4; rev 2 item 11; feature test
step 2). FakeProvider on a FakeClock; the probe's request is fixed and never carries screen content."""

import asyncio
import inspect
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.providers import probe
from hc.providers.base import ProviderRequest
from hc.providers.fake import Fail, FakeProvider, Stall, Text
from hc.providers.probe import (
    DECISION_WARN_S,
    PROBE_MAX_TOKENS,
    PROBE_PROMPT,
    PROBE_SYSTEM,
    STEP_WARN_S,
    ProbeResult,
    probe_latency,
    slow_warning,
)
from hc.telemetry.timing import TimingLog
from unit.providers.check_helpers import advancing_sleep

AGENT = AgentId("agt_cli")


class Capture(FakeProvider):
    def __init__(self, script: Any, clock: FakeClock, name: str = "anthropic") -> None:
        super().__init__(script, sleep=advancing_sleep(clock), name=name)
        self.requests: list[ProviderRequest] = []

    def stream(self, request: ProviderRequest) -> Any:
        self.requests.append(request)
        return super().stream(request)


class Spans:
    def __init__(self) -> None:
        self.spans: list[dict[str, Any]] = []

    def span(self, **fields: Any) -> None:
        self.spans.append(fields)


def run(script: Any, *, model: str = "model-x", timing: Any = None) -> tuple[ProbeResult, Capture]:
    clock = FakeClock()
    provider = Capture(script, clock)
    result = asyncio.run(probe_latency(provider, model, agent=AGENT, clock=clock, timing=timing))
    return result, provider


def test_five_second_ttft_is_measured_and_warned() -> None:
    result, _ = run([Text("ok", delay_s=5.0)])
    assert result == ProbeResult("ok", 5000.0, 5000.0)
    assert slow_warning("planner", "anthropic", "model-x", result) == (
        "hc: slow model: planner (anthropic model-x) took 5.0 s to the first token and 5.0 s in total on its "
        "last check; each step will take at least 5.0 s, over the 3.5 s target."
    )


def test_ttft_and_total_are_separate() -> None:
    result, _ = run([Text("o", delay_s=0.6), Text("k", delay_s=0.2)])
    assert result == ProbeResult("ok", 600.0, 800.0)
    assert slow_warning("planner", "anthropic", "model-x", result) is None


def test_fast_model_no_warning() -> None:
    result, _ = run([Text("ok", delay_s=1.0)])
    assert slow_warning("planner", "anthropic", "model-x", result) is None


def test_decisions_use_their_own_target() -> None:
    result, _ = run([Text("ok", delay_s=0.5)])
    assert slow_warning("decisions", "ollama", "llama3.2:3b", result) == (
        "hc: slow model: decisions (ollama llama3.2:3b) took 0.5 s to the first token and 0.5 s in total on "
        "its last check; each decision check will take at least 0.5 s, over the 0.4 s target."
    )
    assert slow_warning("planner", "ollama", "llama3.2:3b", result) is None


def test_thresholds_are_the_cited_constants() -> None:
    from hc.decide.check import DEFAULT_TIMEOUT_S

    assert STEP_WARN_S == 3.5
    assert DECISION_WARN_S == DEFAULT_TIMEOUT_S == 0.4


def test_no_text_uses_total(monkeypatch: pytest.MonkeyPatch) -> None:
    result, _ = run([])
    assert result.outcome == "ok" and result.ttft_ms is None
    slow = ProbeResult("ok", None, 5000.0)
    assert slow_warning("planner", "anthropic", "model-x", slow) == (
        "hc: slow model: planner (anthropic model-x) gave no text and took 5.0 s in total on its last check; "
        "each step will take at least 5.0 s, over the 3.5 s target."
    )


def test_timeout_golden_and_outcome(monkeypatch: pytest.MonkeyPatch) -> None:
    assert slow_warning("planner", "ollama", "llama3.2:3b", ProbeResult("timeout", None, 15000.0)) == (
        "hc: slow model: planner (ollama llama3.2:3b) didn't answer the latency check within 15 s; each step "
        "will take at least that long."
    )
    monkeypatch.setattr(probe, "FIRST_CHUNK_TIMEOUT_S", 0.01)
    result, _ = run([Stall()])
    assert result.outcome == "timeout" and result.ttft_ms is None


def test_error_outcome_keeps_no_text() -> None:
    spans = Spans()
    result, _ = run([Fail("boom sk-test-SECRET000000000000000000000")], timing=spans)
    assert result.outcome == "error" and result.ttft_ms is None
    assert "SECRET" not in repr(result) and "SECRET" not in repr(spans.spans)
    assert slow_warning("planner", "anthropic", "model-x", result) is None


def test_request_is_the_fixed_constants() -> None:
    _, provider = run([Text("ok")])
    (sent,) = provider.requests
    assert (sent.system, sent.prompt, sent.max_output_tokens, sent.images) == (
        PROBE_SYSTEM, PROBE_PROMPT, PROBE_MAX_TOKENS, ())  # fmt: skip
    assert (sent.app.bundle_id, sent.app.pid, sent.app.name) == (
        "dev.handcuffs.check",
        None,
        "handcuffs check",
    )
    assert (PROBE_SYSTEM, PROBE_PROMPT, PROBE_MAX_TOKENS) == ("Reply with the single word ok.", "ok", 8)


def test_signature_takes_no_content() -> None:
    params = list(inspect.signature(probe_latency).parameters)
    assert params == ["provider", "model", "agent", "clock", "timing"]


def test_spans_are_probe_spans_only(tmp_path: Path) -> None:
    clock = FakeClock()
    log = TimingLog(tmp_path / "logs", clock)
    provider = Capture([Text("ok", delay_s=0.5)], clock)
    asyncio.run(probe_latency(provider, "model-x", agent=AGENT, clock=clock, timing=log))
    log.close()
    import json

    (file,) = (tmp_path / "logs").glob("timing-*.jsonl")
    spans = [json.loads(line) for line in file.read_text().splitlines()]
    assert [s["span"] for s in spans] == ["probe_ttft", "probe"]
    assert all(s["turn"] is None and s["model"] == "model-x" and s["provider"] == "anthropic" for s in spans)
    assert spans[1]["outcome"] == "ok" and spans[0]["ms"] == 500.0


def test_cancellation_passes_through() -> None:
    clock = FakeClock()

    class Interrupt(FakeProvider):
        async def stream(self, request: ProviderRequest) -> Any:  # type: ignore[override]
            raise KeyboardInterrupt
            yield

    with pytest.raises(KeyboardInterrupt):
        asyncio.run(probe_latency(Interrupt([]), "model-x", agent=AGENT, clock=clock, timing=None))
