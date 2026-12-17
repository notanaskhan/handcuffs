"""SpanRecorder: what code that records timing spans needs, as a pure Protocol (no I/O here).

`telemetry.TimingLog` satisfies it; tests pass in-memory fakes. Modules that may not import telemetry
(decide, plan.md 2.1) take a SpanRecorder instead. Fields are ids, names and numbers only (plan.md 4.4).
"""

from typing import Protocol

from hc.core.ids import ActionId, AgentId, TurnId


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
    ) -> None: ...
