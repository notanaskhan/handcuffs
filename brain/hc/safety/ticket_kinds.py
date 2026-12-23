"""Which ticket kind a recorded gate decision may mint, and its wire body (F053, ADR 0037; split out of
tickets.py).

One decision, one kind:
- a focus-change decision (`ledger.Record.focus`: the runtime's `bring_forward` verb, verified pid) mints
  only a `bring_forward` ticket. Its body always says `hold: true`: the brain only ever asks the client to
  keep the app in front until the turn ends (the human's R1 decision, 2026-12-18);
- any other decision mints only an `act` ticket, and only when the gate recorded an act body for it;
- vision-core: a computer-use decision (an `input_body` recorded by hc.safety.cu_body) mints only `input`.
Tightens F037/F049: an act decision can no longer mint a `bring_forward` ticket (a focus change the gate never
judged as one). Both checks run before the ledger record is consumed, so a wrong kind never burns a decision.
"""

from typing import Any

from hc.safety.ledger import Record


def allowed(entry: Record, kind: str) -> bool:
    if kind == "bring_forward":
        return entry.focus is True and entry.input_body is None
    if kind == "input":  # vision-core: only a computer-use decision, and never an act from it
        return entry.focus is not True and entry.input_body is not None and entry.act_body is None
    return kind == "act" and entry.focus is not True and entry.act_body is not None


def body(
    entry: Record, kind: str, *, action_id: str, decision_id: str, wait_ms: int | None
) -> dict[str, Any]:
    """The body the MAC covers, before the Live binding is added. Call only after `allowed`."""
    if kind == "act":
        assert entry.act_body is not None
        return dict(entry.act_body)
    if kind == "input":
        assert entry.input_body is not None
        return dict(entry.input_body)
    return {"action_id": action_id, "decision_id": decision_id, "app": dict(entry.app_target),
            "wait_ms": wait_ms, "hold": True}  # fmt: skip
