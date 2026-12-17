"""F030 guardrail: Session.submit / submit_confirmed are the only paths to the dispatcher; one Gate."""

import shutil
from pathlib import Path

import pytest

from guardrails.session_choke import violations

HC = Path(__file__).parents[2] / "brain/hc"


def test_clean_tree_has_no_violations() -> None:
    assert violations(HC) == []


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    copy = tmp_path / "hc"
    shutil.copytree(HC, copy, ignore=shutil.ignore_patterns("__pycache__"))
    return copy


def check(tree: Path, rel: str, source: str) -> list[str]:
    path = tree / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    return [v for v in violations(tree) if v.startswith(f"{rel}:")]


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("session/run_once.py", "async def f(d, a, c):\n    return await d.dispatch(a, c)\n"),
        ("session/other.py", "async def f(d, g, a, c):\n    return await d.dispatch_confirmed(g, a, c)\n"),
        ("cli/run_cmd.py", "def f(g):\n    return Dispatcher(g, emit=print)\n"),
        ("session/run_once.py", "from hc.safety.gate import Gate\ndef f(s):\n    return Gate(s)\n"),
        ("session/other.py", "def f(d):\n    return getattr(d, 'dispatch')\n"),
        ("session/session.py", "class Session:\n    async def run(self, a):\n        await a.dispatch(a)\n"),
        ("session/session.py", "class Session:\n    def reset(self, s):\n        self.gate = Gate(s)\n"),
        ("act/observe.py", "async def f(d, a, c):\n    return await d.dispatch(a, c)\n"),
        # Non-call loads hand the method out (security review LOW).
        ("session/run_once.py", "def f(d):\n    send = d.dispatch\n    return send\n"),
        ("cli/run_cmd.py", "def f(s):\n    return s._dispatcher.dispatch_confirmed\n"),
        ("session/session.py", "class Session:\n    def leak(self):\n        return self._d.dispatch\n"),
        ("session/other.py", "def f(d, g):\n    d.dispatch = g\n"),
        ("session/session.py", "class Session:\n    async def submit(self, a):\n"
                               "        self.raw = self._dispatcher.dispatch\n"),
    ],
)  # fmt: skip
def test_other_paths_to_the_dispatcher_are_refused(tree: Path, rel: str, source: str) -> None:
    assert check(tree, rel, source) != []


def test_session_methods_are_allowed(tree: Path) -> None:
    source = (
        "class Session:\n"
        "    def __init__(self, s):\n        self.gate = Gate(s)\n"
        "        self.d = Dispatcher(self.gate, emit=print)\n"
        "    async def submit(self, a):\n        return await self.d.dispatch(a, 1)\n"
        "    async def submit_confirmed(self, g, a):\n"
        "        return await self.d.dispatch_confirmed(g, a, 1)\n"
    )  # fmt: skip
    assert check(tree, "session/session.py", source) == []
