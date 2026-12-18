"""F062 guardrails (docs/sprints/F062.md § 5 I1/I5/I8/I12, Rev 2 R7/R9, Rev 3 S3.4), each with a planted test.

- T7 / I1: hc/act/journal.py imports nothing that writes, serialises or logs, defines no export, and holds no
  wire status/reason literals (F061's classify decides; the journal's own names are allowed).
- I5: in `ActSender.deliver`, nothing is awaited between `journal.record(` and the write.
- R7: every `ActSender(` call site passes `journal=`.
- I12: only the allowed modules import hc.act.journal (never prompts, decide, providers, observe...).
- T23 / I8: production ActWiring passes no `onPlan:` (the client keeps no copy of typed text).
- R9: the canary appears only in F062's test support.
"""

import ast
from pathlib import Path

from hc.session.outcome import FAILURE_REASONS, REFUSAL_REASONS

ROOT = Path(__file__).resolve().parents[2]
HC = ROOT / "brain/hc"
JOURNAL = HC / "act/journal.py"
FIX = "Fix: the undo journal lives in memory only and is read only for undo (docs/sprints/F062.md, ADR 0048)"
BANNED = {"os", "io", "pathlib", "shutil", "tempfile", "pickle", "shelve", "sqlite3", "json", "marshal",
          "logging", "hc.core.owned_file", "hc.telemetry"}  # fmt: skip
EXPORTS = {"to_json", "to_dict", "__getstate__", "__reduce__", "__reduce_ex__", "dump", "dumps", "save"}
WIRE_LITERALS = {"verified", "failed", "unverifiable", "refused"} | FAILURE_REASONS | REFUSAL_REASONS
ALLOWED_IMPORTERS = {"session/act_send.py", "session/act_journal.py", "cli/run_cmd.py", "act/undo.py"}


def imported(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names |= {f"{node.module}.{alias.name}" for alias in node.names}
    return names


def journal_violations(source: str) -> list[str]:
    tree = ast.parse(source)
    bad = [
        f"import {m}" for m in sorted(imported(tree)) if any(m == b or m.startswith(b + ".") for b in BANNED)
    ]
    bad += [f"def {n.name}" for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in EXPORTS]  # fmt: skip
    bad += [f"literal {n.value!r}" for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and n.value in WIRE_LITERALS]  # fmt: skip
    return bad


def test_the_journal_never_does_io_exports_or_wire_literals() -> None:
    assert journal_violations(JOURNAL.read_text(encoding="utf-8")) == [], FIX


def test_planted_journal_violations_are_caught() -> None:
    source = JOURNAL.read_text(encoding="utf-8")
    assert journal_violations("import json\n" + source) == ["import json"]  # M10
    assert journal_violations(source + "\ndef to_dict(self):\n    return {}\n") == ["def to_dict"]
    assert journal_violations(source + "\nX = 'failed'\n") == ["literal 'failed'"]  # M30
    assert journal_violations("from pathlib import Path\n" + source) != []
    assert journal_violations("import logging.handlers\n" + source) != []


def awaits_between_record_and_send(source: str) -> list[int]:
    tree = ast.parse(source)
    deliver = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "deliver")
    records = [n.lineno for n in ast.walk(deliver)
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "record"]  # fmt: skip
    assert records, "deliver must record the act in the journal (F062 I5)"
    sends = [n.lineno for n in ast.walk(deliver) if isinstance(n, ast.Await) and isinstance(n.value, ast.Call)
             and isinstance(n.value.func, ast.Name) and n.value.func.id == "send"]  # fmt: skip
    assert sends and min(records) < min(sends), "the journal entry comes before the write (F062 I5)"
    return sorted(n.lineno for n in ast.walk(deliver)
                  if isinstance(n, ast.Await) and min(records) < n.lineno < min(sends))  # fmt: skip


def test_nothing_is_awaited_between_the_journal_entry_and_the_write() -> None:
    assert awaits_between_record_and_send((HC / "session/act_send.py").read_text(encoding="utf-8")) == [], FIX


def test_planted_await_after_record_is_caught() -> None:
    source = (HC / "session/act_send.py").read_text(encoding="utf-8")
    planted = source.replace(
        "            send = self._send\n",
        "            await asyncio.sleep(0)\n            send = self._send\n",
        1,
    )
    assert planted != source and awaits_between_record_and_send(planted) != []


def senders_without_journal(root: Path) -> list[str]:
    bad: list[str] = []
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            name = getattr(node, "func", None)
            called = getattr(name, "id", getattr(name, "attr", None))
            if (
                isinstance(node, ast.Call)
                and called == "ActSender"
                and "journal" not in {k.arg for k in node.keywords}
            ):
                bad.append(f"{path.relative_to(root)}:{node.lineno}")
    return bad


def test_every_sender_is_built_with_a_journal() -> None:
    assert senders_without_journal(HC) == [], FIX


def test_planted_sender_without_a_journal_is_caught(tmp_path: Path) -> None:
    (tmp_path / "x.py").write_text("s = ActSender(stopped=f, clock=c)\n", encoding="utf-8")
    assert senders_without_journal(tmp_path) == ["x.py:1"]


def journal_importers(root: Path) -> set[str]:
    found: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        names = imported(ast.parse(path.read_text(encoding="utf-8")))
        if any(
            n == "hc.act.journal" or n.startswith("hc.act.journal.") for n in names
        ) or "hc.act.journal" in {n.rsplit(".", 1)[0] for n in names if n.startswith("hc.act.")}:
            found.add(str(path.relative_to(root)))
    return found - {"act/journal.py"}


def test_only_the_undo_path_reads_the_journal() -> None:
    """I12: journal text never reaches a model (no prompts/decide/providers/observe/agents import)."""
    assert journal_importers(HC) <= ALLOWED_IMPORTERS, FIX


def test_planted_prompt_import_is_caught(tmp_path: Path) -> None:
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts/planner.py").write_text("from hc.act.journal import UndoJournal\n", encoding="utf-8")
    (tmp_path / "decide.py").write_text("import hc.act.journal\n", encoding="utf-8")
    assert journal_importers(tmp_path) == {"prompts/planner.py", "decide.py"}  # M25


def test_production_wiring_passes_no_insert_plan_hook() -> None:
    """T23 / I8."""
    wiring = (ROOT / "app/Sources/HCClient/ActWiring.swift").read_text(encoding="utf-8")
    assert "onPlan:" not in wiring, FIX


def test_the_canary_lives_only_in_f062_test_support() -> None:
    stem = "hc-cnry" + "-"
    files = [p for base in ("brain", "tests", "app", "protocol") for p in (ROOT / base).rglob("*")
             if p.is_file() and p.suffix in (".py", ".swift", ".json")]  # fmt: skip
    hits = [str(p.relative_to(ROOT)) for p in files if stem in p.read_text(encoding="utf-8", errors="ignore")]
    assert hits == ["tests/unit/act/journal_support.py"]
