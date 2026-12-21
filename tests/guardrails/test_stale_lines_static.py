"""F067 guardrail (docs/sprints/F067.md § 5): `hc/session/stale_lines.py` only judges. It never sends,
submits,
dispatches or builds an act, never imports act/wire send code and never reads an attribute named `readback`.
A pure scan over source text, with a planted test."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "brain/hc/session/stale_lines.py"
BANNED_CALLS = frozenset({"submit", "submit_confirmed", "dispatch", "dispatch_confirmed", "send", "deliver",
                          "open", "write_text", "write_bytes"})  # fmt: skip
BANNED_MODULES = ("hc.act", "hc.wire.codec", "hc.wire.outbox", "hc.session.act_send", "hc.safety.tickets")
FIX = "Fix: plan_stale only refuses; the step goes on through Session.submit and the gate (F067 I5)"


def violations(source: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name in BANNED_CALLS:
                found.append(f"call {name} at {node.lineno}")
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(BANNED_MODULES):
            found.append(f"import from {node.module}")
        if isinstance(node, ast.Import):
            found += [f"import {a.name}" for a in node.names if a.name.startswith(BANNED_MODULES)]
        if isinstance(node, ast.Attribute) and node.attr == "readback":
            found.append(f"reads readback at {node.lineno}")
    return found


def test_stale_lines_only_judges() -> None:
    assert violations(MODULE.read_text(encoding="utf-8")) == [], FIX


def test_the_scan_catches_a_plant() -> None:
    plant = ("from hc.act.dispatcher import Dispatcher\nimport hc.wire.codec\n"
             "async def f(s, r):\n    await s.submit(1)\n    return r.readback\n")  # fmt: skip
    assert len(violations(plant)) == 4
