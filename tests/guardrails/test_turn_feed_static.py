"""F066 guardrail (docs/sprints/F066.md I2, Rev 2 R7, security LOW L3): the planner stream's reader never
acts, never prints and never sees the Session.

`brain/hc/session/turn_feed.py` may import only ALLOWED modules, must not name anything that acts, prints,
logs or reflects (BANNED), calls `stream_turn` only inside `TurnFeed._read` as the argument of
`contextlib.aclosing`, and only `brain/hc/session/run_once.py` may import it. Each rule has a planted
self-test. Known limits as the other AST guardrails: review catches what a name scan can't.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
FEED = ROOT / "brain/hc/session/turn_feed.py"
IMPORTER = "brain/hc/session/run_once.py"
SCANNED = ("brain/hc", "bench", "tools")
ALLOWED = frozenset({
    "asyncio", "contextlib", "dataclasses", "enum", "collections", "collections.abc", "typing",
    "hc.core.clock", "hc.core.ids", "hc.core.refs", "hc.core.spans", "hc.lang.dedupe",
    "hc.providers.base", "hc.providers.run", "hc.providers.vision",
    "hc.providers.anthropic_events", "hc.providers.gemini_events",  # L1: their STOPPED constants only
    "hc.prompts.planner", "hc.session.run_cost", "hc.telemetry.timing",
})  # fmt: skip
BANNED_IMPORT_PARTS = ("run_once", "live_confirm", "verify_step", "confirm", "hc.act", "hc.safety", "hc.wire",
                       "act_send", "session.session")  # fmt: skip
BANNED = frozenset({
    "print", "out", "err", "logging", "log", "logger", "_emit", "emit",  # no output of any kind
    "submit", "submit_confirmed", "dispatch", "dispatch_confirmed", "send", "acts", "sender", "deliver",
    "session", "Session",  # L3: the reader gets the ledger and a cost callable, never the Session
    "getattr", "setattr", "__import__", "importlib", "eval", "exec", "compile", "globals", "vars",
})  # fmt: skip
PACKAGES = frozenset(
    {"hc", "hc.session", "hc.providers"}
)  # `from <package> import <module>`: the module is checked
FIX = "Fix: the reader only reads the stream (docs/sprints/F066.md I2); act and print in run_once._turn"


def _imports(tree: ast.AST) -> list[str]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            found.append(base)
            found += [f"{base}.{a.name}" for a in node.names if base in PACKAGES]
    return found


def check(source: str) -> list[str]:
    tree = ast.parse(source)
    bad = []
    for name in _imports(tree):
        if any(part in name for part in BANNED_IMPORT_PARTS):
            bad.append(f"imports {name}")
        elif name not in ALLOWED and name not in PACKAGES:
            bad.append(f"imports {name} (not on ALLOWED)")
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in BANNED:
            bad.append(f"line {node.lineno}: names {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in BANNED:
            bad.append(f"line {node.lineno}: names .{node.attr}")
        elif isinstance(node, ast.arg) and node.arg in BANNED:
            bad.append(f"line {node.lineno}: takes {node.arg}")
    bad += _stream_sites(tree)
    return bad


def _stream_sites(tree: ast.AST) -> list[str]:
    bad = []
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "stream_turn"
        ):
            continue
        holder = parents.get(node)
        wrapped = (isinstance(holder, ast.Call) and ast.unparse(holder.func) == "contextlib.aclosing"
                   and holder.args and holder.args[0] is node)  # fmt: skip
        scope = holder
        while scope is not None and not isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef):
            scope = parents.get(scope)
        cls = parents.get(scope) if scope is not None else None
        where = f"{getattr(cls, 'name', '?')}.{getattr(scope, 'name', '?')}"
        if not wrapped or where != "TurnFeed._read":
            bad.append(
                f"line {node.lineno}: stream_turn outside contextlib.aclosing in TurnFeed._read ({where})"
            )
    return bad


def importers(root: Path) -> list[str]:
    found = []
    for top in SCANNED:
        for path in sorted((root / top).rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            for name in _imports(ast.parse(path.read_text(encoding="utf-8"))):
                if name == "hc.session.turn_feed" and rel != IMPORTER:
                    found.append(rel)
    return found


def test_the_reader_only_reads() -> None:
    assert check(FEED.read_text(encoding="utf-8")) == [], FIX


def test_only_run_once_imports_the_feed() -> None:
    assert importers(ROOT) == [], FIX


GOOD = """
import contextlib
from hc.providers.run import stream_turn
class TurnFeed:
    async def _read(self):
        async with contextlib.aclosing(stream_turn(self.p, self.r)) as chunks:
            pass
"""


def test_the_planted_good_reader_passes() -> None:
    assert check(GOOD) == []


def test_planted_violations_are_caught() -> None:
    plants = [
        GOOD + "from hc.session import verify_step\n",  # mutant 26
        GOOD + "import hc.session.verify_step\n",
        GOOD + "from hc.session.live_confirm import LiveConfirm\n",
        GOOD + "from hc.session.confirm_types import CancelReason\n",
        GOOD + "from hc.act.dispatcher import Dispatched\n",
        GOOD + "import json\n",
        GOOD + "def f():\n    print('x')\n",
        GOOD + "def f(io):\n    io.out('x')\n",
        GOOD + "import logging\n",
        GOOD + "def f(s, a):\n    return s.submit(a)\n",
        GOOD + "def f(session):\n    return 1\n",
        GOOD + "def f(o):\n    return getattr(o, 'submit')\n",
        GOOD + "def f():\n    return __import__('os')\n",
        GOOD + "def f():\n    eval('1')\n",
        GOOD + "def f():\n    return stream_turn(1, 2)\n",
        GOOD.replace("contextlib.aclosing(stream_turn(self.p, self.r))", "stream_turn(self.p, self.r)"),
    ]
    for plant in plants:
        assert check(plant) != [], plant


def test_a_planted_second_importer_is_caught(tmp_path: Path) -> None:
    (tmp_path / "brain/hc/cli").mkdir(parents=True)
    (tmp_path / "brain/hc/session").mkdir(parents=True)
    (tmp_path / "bench").mkdir()
    (tmp_path / "tools").mkdir()
    (tmp_path / "brain/hc/cli/x.py").write_text("from hc.session.turn_feed import TurnFeed\n")
    (tmp_path / "brain/hc/cli/y.py").write_text("from hc.session import turn_feed\n")
    (tmp_path / "brain/hc/session/run_once.py").write_text("from hc.session.turn_feed import TurnFeed\n")
    assert importers(tmp_path) == ["brain/hc/cli/x.py", "brain/hc/cli/y.py"]
