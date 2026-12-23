"""F048 meta tests: a new module that produces an act or calls the dispatcher without a registry record fails.

Each test plants code in a tmp copy of the scanned trees (brain/hc, bench, tools), as the other guardrails do.
"""

import dataclasses
import shutil
from pathlib import Path

import pytest

from guardrails import action_path_scan
from guardrails.action_path_scan import violations
from guardrails.action_paths import PATHS, ROOTS

ROOT = Path(__file__).parents[2]
REGISTRY = "tests/guardrails/action_paths.py"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for root in ROOTS:
        shutil.copytree(ROOT / root, tmp_path / root, ignore=shutil.ignore_patterns("__pycache__", "results"))
    return tmp_path


def plant(repo: Path, rel: str, source: str) -> list[str]:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    return violations(repo)


def edit(repo: Path, rel: str, old: str, new: str) -> list[str]:
    path = repo / rel
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1))
    return violations(repo)


def assert_flagged(found: list[str], rel: str, *words: str) -> None:
    hits = [v for v in found if rel in v]
    assert hits, found
    assert all("Fix:" in v and REGISTRY in v for v in hits), hits
    assert all(any(w in v for v in hits) for w in words), hits


SESSION_PY, DISPATCHER_PY = "brain/hc/session/session.py", "brain/hc/act/dispatcher.py"
PLANTED = [
    ("brain/hc/instant/matcher.py", "async def match(session, action):\n"
                                    "    return await session.submit(action)\n"),
    ("brain/hc/act/undo.py", "from hc.core.action import Action\nasync def undo(d, c, **kw):\n"
                             "    a = Action(**kw)\n    return await d._d.dispatch(a, c)\n"),
    ("brain/hc/server/mcp.py", "async def tool(s, g, a):\n    return await s.submit_confirmed(g, a)\n"),
    ("bench/harness.py", "from hc.session.session import Session\nasync def run(s: Session, a):\n"
                         "    return await s.submit(a)\n"),
    ("tools/drive.py", "async def f(s, a):\n    await s.submit(a)\n"),
    ("brain/hc/session/replay.py", "def f(session):\n    go = session.submit\n    return go\n"),
    ("brain/hc/cli/x.py", "def f(s):\n    return getattr(s, 'submit_confirmed')\n"),
    ("brain/hc/cli/y.py", "import operator\nf = operator.attrgetter('_dispatcher.dispatch')\n"),
    ("brain/hc/cli/z.py", "def f(s):\n    return vars(s)['submit']\n"),
    ("brain/hc/cli/w.py", "from operator import methodcaller\ng = methodcaller('submit', 1)\n"),
    ("brain/hc/act/bring.py", "from hc.wire.codec import BringForward\ndef f(**kw):\n"
                              "    return BringForward(**kw)\n"),
    ("brain/hc/session/alias.py", "from hc.lang.actions import to_action as ta\n"),
    ("brain/hc/session/steal.py", "from hc.act.dispatcher import _act_from_ticket\n"),
    ("brain/hc/session/arm.py", "def arm(s):\n    s._dispatcher._armed = lambda: True\n"),
    ("brain/hc/act/sub.py", "from hc.act.dispatcher import Dispatcher\nclass D(Dispatcher):\n    pass\n"),
    ("brain/hc/session/sub.py", "from hc.session import session\nclass S(session.Session):\n    pass\n"),
    ("brain/hc/session/two.py", "from hc.core.ids import AgentId\nB = AgentId('agt_bob')\n"),
]  # fmt: skip


@pytest.mark.parametrize(("rel", "source"), PLANTED, ids=[p[0] for p in PLANTED])
def test_an_unregistered_module_fails_with_fix_it_text(repo: Path, rel: str, source: str) -> None:
    assert_flagged(plant(repo, rel, source), rel)


def test_class_level_reference_is_reported_under_its_class(repo: Path) -> None:
    rel = "brain/hc/session/x.py"
    found = plant(repo, rel, "from hc.session.session import Session\nclass X:\n    go = Session.submit\n")
    assert_flagged(found, rel, "<class X>")


def test_module_level_reference_is_reported_under_module(repo: Path) -> None:
    rel = "brain/hc/session/x.py"
    assert_flagged(plant(repo, rel, "from hc.session import run_once\ngo = run_once.Session.submit\n"), rel,
                   "<module>")  # fmt: skip


def test_bare_strings_are_data(repo: Path) -> None:
    assert plant(repo, "brain/hc/safety/words.py", "WORDS = ('submit', 'dispatch', '_ready', 'Act')\n") == []


# --- check A: the dispatcher chain and its private attributes -----------------------------------------------


def test_session_replay_reaching_ready_fails(repo: Path) -> None:
    found = edit(repo, SESSION_PY, "    def _lock(self",
                 "    def replay(self, d, a):\n"
                 "        return self._dispatcher._ready(d, d, a, self.ctx, frozenset())\n\n"
                 "    def _lock(self")  # fmt: skip
    assert_flagged(found, SESSION_PY, "Session.replay", "_ready")


@pytest.mark.parametrize(
    ("old", "new", "words"),
    [
        ("    def _live_ready(",
         "    def again(self, d, a, c, r):\n        return self._ready(d, d, a, c, r)\n\n"
                               "    def _live_ready(", "Dispatcher.again"),
        ("message = _act_from_ticket(ticket,", "message = _act_from_ticket(forged,", "self._tickets.issue"),
        ("def _keyed(", "def _other(t):\n    return Act(v=1, **t)\n\n\ndef _keyed(",
         "outside _act_from_ticket"),
        ("return self._ready(decision, decision, action, ctx, redact)",
         "return self._ready(decision, other, action, ctx, redact)", "await self._gate.decide"),
        ("return self._ready(decision, grant, action, ctx, redact)",
         "return self._ready(decision, decision, action, ctx, redact)", "ConfirmedDecision"),
        ("def _act_from_ticket(ticket: GateTicket,", "def _act_from_ticket(ticket: object,", "GateTicket"),
        ("            message_id = f\"msg_{secrets.token_hex(12)}\"\n",
         "            message_id = f\"msg_{secrets.token_hex(12)}\"\n"
         "            ticket = grant\n",
         "bound once"),
    ],
)  # fmt: skip
def test_breaking_the_dispatcher_chain_fails(repo: Path, old: str, new: str, words: str) -> None:
    assert_flagged(edit(repo, DISPATCHER_PY, old, new), DISPATCHER_PY, words)


def test_an_extra_dispatcher_parameter_and_method_are_tolerated(repo: Path) -> None:
    """F034 adds a `stopped` callable; that is fine while it doesn't reach `_ready`."""
    found = edit(repo, DISPATCHER_PY, "    def _live_ready(",
                 "    def stopped_now(self) -> bool:\n        return False\n\n"
                 "    def _live_ready(")  # fmt: skip
    assert found == []


# --- check B: entries and callers against the registry ------------------------------------------------------


def test_a_registered_entry_without_a_gate_call_fails(repo: Path) -> None:
    vision = "return await self._dispatcher.dispatch(action, self.ctx)"
    edit(repo, SESSION_PY, vision, "return None")
    found = edit(repo, SESSION_PY, "done = await self._dispatcher.dispatch(action, self.ctx)", "done = None")
    assert any("planner" in v and "has no gate call" in v and REGISTRY in v for v in found), found


def test_a_stale_caller_fails(repo: Path) -> None:
    found = edit(
        repo,
        "brain/hc/session/run_once.py",
        "await session.submit(action)",  # F183: the action is kept for the card
        "await session.other(action)",
    )
    assert any("never calls .submit" in v and REGISTRY in v for v in found), found


def test_a_registered_new_path_is_clean(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rel = "brain/hc/instant/matcher.py"
    plant(repo, rel, "async def match(session, action):\n    return await session.submit(action)\n")
    instant = dataclasses.replace(
        PATHS[0], name="instant", feature="F091", callers=frozenset({f"{rel}:match"})
    )
    monkeypatch.setattr(action_path_scan, "PATHS", (*PATHS, instant))
    assert violations(repo) == []


def test_a_not_path_with_a_reason_is_clean(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rel = "brain/hc/telemetry/pool.py"
    plant(repo, rel, "def flush(executor, fn):\n    return executor.submit(fn)\n")
    reason = "concurrent.futures executor: runs a callable, not an Action"
    monkeypatch.setattr(
        action_path_scan,
        "NOT_PATHS",
        {**action_path_scan.NOT_PATHS, (rel, "flush", "executor.submit"): reason},
    )
    assert violations(repo) == []
