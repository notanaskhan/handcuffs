"""F063 guardrails (docs/sprints/F063.md § 1, § 5 I1/I6, T20), each with a planted control.

- The undo modules hold journal text: they import nothing that logs, writes or serialises (no logging, json,
  os, io, pathlib, pickle, telemetry).
- `hc/act/undo.py` is pure: no session, dispatcher, codec or asyncio import (the act goes through
  `Session.submit`, called only from `hc/session/undo_step.py`).
- The session-side undo modules read the journal only through `hc.act.undo`.
"""

import ast
from pathlib import Path

from guardrails.test_journal_static import imported

ROOT = Path(__file__).resolve().parents[2]
HC = ROOT / "brain/hc"
UNDO = HC / "act/undo.py"
SESSION_UNDO = sorted((HC / "session").glob("undo_*.py"))
NO_IO = {"logging", "json", "os", "io", "pathlib", "pickle", "shelve", "sqlite3", "marshal", "tempfile",
         "hc.telemetry", "hc.core.owned_file"}  # fmt: skip
PURE_BANNED = {"asyncio", "hc.session", "hc.act.dispatcher", "hc.wire.codec", "hc.providers", "hc.prompts"}
FIX = "Fix: undo holds typed text; it never logs or writes it, and acts only via Session.submit (docs/sprints/F063.md)"


def hits(source: str, banned: set[str]) -> list[str]:
    names = imported(ast.parse(source))
    return sorted(m for m in names if any(m == b or m.startswith(b + ".") for b in banned))


def test_the_session_undo_modules_exist() -> None:
    names = {p.name for p in SESSION_UNDO}
    assert {"undo_step.py", "undo_text.py", "undo_offer.py"} <= names


def test_undo_modules_never_log_or_write() -> None:
    for path in [UNDO, *SESSION_UNDO]:
        assert hits(path.read_text(encoding="utf-8"), NO_IO) == [], f"{path.name}: {FIX}"


def test_the_pure_part_never_reaches_the_session_or_the_wire() -> None:
    assert hits(UNDO.read_text(encoding="utf-8"), PURE_BANNED) == [], FIX


def test_session_undo_reads_the_journal_only_through_act_undo() -> None:
    for path in SESSION_UNDO:
        assert hits(path.read_text(encoding="utf-8"), {"hc.act.journal"}) == [], f"{path.name}: {FIX}"


def test_planted_imports_are_caught() -> None:
    assert hits("import logging\n", NO_IO) == ["logging"]
    assert hits("from hc.session.session import Session\n", PURE_BANNED) == [
        "hc.session.session", "hc.session.session.Session"
    ]
    assert hits("import json as j\n", NO_IO) == ["json"]
