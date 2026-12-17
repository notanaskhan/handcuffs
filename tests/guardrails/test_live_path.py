"""F036 guardrails (tests/guardrails/live_path.py): Mode.LIVE is produced only in Session.begin_turn,
LiveState is armed only by live_arm._arm, and the stop hook is installed only by LiveRun.install. Planted-code
meta tests copy brain/hc to a temp dir and must each be flagged with fix-it text."""

import shutil
from pathlib import Path

import pytest

from guardrails.live_path import all_problems

HC = Path(__file__).parents[2] / "brain/hc"


def test_real_tree_is_clean() -> None:
    assert all_problems(HC) == []


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "hc"
    shutil.copytree(HC, root, ignore=shutil.ignore_patterns("__pycache__"))
    return root


def plant(root: Path, rel: str, source: str, *, append: bool = False) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") + "\n" if append and path.exists() else ""
    path.write_text(text + source, encoding="utf-8")


GATE = "from hc.safety.gate import GateContext, Mode\n"
PLANTED = [
    # Mode.LIVE produced outside Session.begin_turn, one per form (Rev 2 item 2).
    ("cli/kw.py", GATE + "def f(r):\n    return GateContext(resolver=r, mode=Mode.LIVE)\n",
     "Session.begin_turn"),
    ("cli/assign.py", GATE + "def f(s):\n    m = Mode.LIVE\n    return m\n", "Session.begin_turn"),
    ("cli/attr.py", GATE + "def f(s):\n    s.mode = Mode.LIVE\n", "Session.begin_turn"),
    ("cli/repl.py", "import dataclasses\n" + GATE + "def f(c):\n"
                    "    return dataclasses.replace(c, mode=Mode.LIVE)\n", "Session.begin_turn"),
    ("cli/value.py", GATE + "def f():\n    return Mode('live')\n", "Session.begin_turn"),
    ("cli/name.py", GATE + "def f():\n    return Mode['LIVE']\n", "Session.begin_turn"),
    ("cli/getattr.py", GATE + "def f():\n    return getattr(Mode, 'LIVE')\n", "Session.begin_turn"),
    ("cli/pos.py", GATE + "def f(g, a):\n    return g(a, Mode.LIVE)\n", "Session.begin_turn"),
    ("cli/ret.py", GATE + "def f():\n    return Mode.LIVE\n", "Session.begin_turn"),
    # LiveState armed from anywhere but live_arm._arm.
    ("cli/arm.py", "from hc.session.live import LiveState\nfrom hc.session.arming import ArmOutcome\n"
                   "def f(o: ArmOutcome, live: LiveState):\n    live.begin(o, stopped=lambda: False)\n",
     "live_arm.py _arm"),
    ("cli/arm2.py", "from hc.session import live\ndef f(o, s):\n    s.begin(o, stopped=lambda: False)\n",
     "live_arm.py _arm"),
    ("cli/flag.py", "def f(state):\n    state._on = True\n", "live_arm.py _arm"),
    ("cli/hook.py", "def f(switch, g):\n    switch.add_stop_hook(g)\n", "LiveRun.install"),
]  # fmt: skip


@pytest.mark.parametrize(("rel", "source", "fix"), PLANTED, ids=[p[0] for p in PLANTED])
def test_planted_code_is_flagged_with_fix_it_text(tree: Path, rel: str, source: str, fix: str) -> None:
    plant(tree, rel, source)
    problems = all_problems(tree)
    assert any(rel in p and "Fix" in p and fix in p for p in problems), problems


@pytest.mark.parametrize(
    "source",
    [
        "def sneaky(self):\n        self._on = True\n",
        "def end(self):\n        self._on = 1\n",
    ],
)
def test_live_state_flag_set_true_outside_begin_is_flagged(tree: Path, source: str) -> None:
    path = tree / "session/live.py"
    text = path.read_text(encoding="utf-8").replace(
        "    def end(self) -> bool:", "    " + source + "\n    def end(self) -> bool:", 1
    )
    path.write_text(text, encoding="utf-8")
    assert any("LiveState.begin" in p for p in all_problems(tree))


def test_comparisons_stay_allowed(tree: Path) -> None:
    plant(tree, "cli/cmp.py", GATE + "def f(d):\n    return d.mode is Mode.LIVE or d.mode == Mode.LIVE\n"
          "def g(d):\n    return d.mode in (Mode.REHEARSAL,) and d.mode != Mode.LIVE\n")  # fmt: skip
    assert all_problems(tree) == []


def test_the_begin_turn_site_is_the_only_producer(tree: Path) -> None:
    path = tree / "session/session.py"
    text = path.read_text(encoding="utf-8")
    assert "self.ctx = replace(self.ctx, mode=Mode.LIVE)" in text
    path.write_text(text.replace("    def end_turn(self) -> None:",
                                 "    def other(self) -> None:\n"
                                 "        self.ctx = replace(self.ctx, mode=Mode.LIVE)\n"
                                 "\n    def end_turn(self) -> None:", 1), encoding="utf-8")  # fmt: skip
    assert any("session/session.py" in p for p in all_problems(tree))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # Evaluator MEDIUM 3: the F048 exception admits only the one Live statement.
        ("self.ctx = replace(self.ctx, mode=Mode.LIVE)", "self.ctx = replace(self.ctx, private_app=None)"),
        ("self.ctx = replace(self.ctx, mode=Mode.LIVE)",
         "self.ctx = replace(self.ctx, mode=Mode.LIVE, labels=None)"),
        ("if self._live() is True:", "if self._live():"),
        ("if self._live() is True:", "if True:"),
        ("        self.resolver.load(table, shown_refs)",
         "        self.ctx = replace(self.ctx, private_app=None)\n"
         "        self.resolver.load(table, shown_refs)"),
    ],
)  # fmt: skip
def test_begin_turn_stores_only_the_live_mode(tree: Path, old: str, new: str) -> None:
    path = tree / "session/session.py"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    assert any("begin_turn" in p and "Fix" in p for p in all_problems(tree)), all_problems(tree)


LANGUAGE_STORE = "self.ctx = replace(self.ctx, ui_language=code)"


@pytest.mark.parametrize(
    "new",
    [
        # F179 (b): the turn-language store changes ui_language only: never Private mode, labels or Live.
        "self.ctx = replace(self.ctx, ui_language=code, private_app=None)",
        "self.ctx = replace(self.ctx, ui_language=code, mode=Mode.LIVE)",
        "self.ctx = replace(self.ctx, private_app=None)",
        "self.ctx = replace(self.ctx, ui_language=code)\n"
        "        self.ctx = replace(self.ctx, labels=None)",
    ],
)  # fmt: skip
def test_the_turn_language_store_changes_only_ui_language(tree: Path, new: str) -> None:
    path = tree / "session/session.py"
    text = path.read_text(encoding="utf-8")
    assert LANGUAGE_STORE in text
    path.write_text(text.replace(LANGUAGE_STORE, new, 1), encoding="utf-8")
    assert any("_turn_language" in p and "Fix" in p for p in all_problems(tree)), all_problems(tree)
