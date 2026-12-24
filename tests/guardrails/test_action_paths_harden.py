"""F048 Rev 4 (security re-check): socket-level sends, acts validated without naming Act, gutting the gate,
and loading the resolver. Each case plants code in a tmp copy of the scanned trees.
"""

from pathlib import Path

import pytest

import hc.session.session as session_module
from guardrails.action_path_drivers import DRIVERS, rig
from guardrails.test_action_paths_meta import (  # noqa: F401  (repo is a fixture)
    SESSION_PY,
    assert_flagged,
    edit,
    plant,
    repo,
)
from hc.safety.gate import Gate

PLANTED = [
    # 1. socket-level sends around the server
    ("brain/hc/session/sock.py", "import asyncio\nasync def f(writer, b):\n"
                                 "    loop = asyncio.get_running_loop()\n"
                                 "    await loop.sock_sendall(writer.get_extra_info('socket'), b)\n"),
    ("brain/hc/session/sock2.py", "def f(writer, b):\n    writer.get_extra_info('socket').send(b)\n"),
    ("brain/hc/session/sock3.py", "import os\ndef f(fd, b):\n    os.writev(fd, [b])\n"),
    ("brain/hc/session/sock4.py", "def f(s, b):\n    s.sendall(b)\n"),
    ("brain/hc/session/sock5.py", "import os\ndef f(fd, b):\n    os.pwrite(fd, b, 0)\n"),
    # 2. an act validated without naming Act
    ("brain/hc/session/adapt.py", "from hc.wire import codec\ndef f(raw):\n"
                                  "    return codec._ADAPTER.validate_json(raw)\n"),
    ("brain/hc/session/adapt2.py", "from hc.wire.codec import _ADAPTER\n"),
    ("brain/hc/session/adapt3.py", "from hc.wire import codec as c\ndef f(d):\n"
                                   "    return c.Hello.model_validate(d)\n"),
    ("brain/hc/session/adapt4.py", "import hc.wire.codec\ndef f(d):\n"
                                   "    return hc.wire.codec._ADAPTER.validate_python(d)\n"),
    ("brain/hc/session/adapt5.py", "from hc.wire.session import HELLO\ndef f(d):\n"
                                   "    return HELLO.model_validate_json(d)\n"),
    # 3. gutting the gate
    ("brain/hc/cli/g1.py", "def f(s):\n    s.gate._stages = ()\n"),
    ("brain/hc/cli/g2.py", "def f(s, fn):\n    vars(s.gate)['decide'] = fn\n"),
    ("brain/hc/cli/g3.py", "def f(s, fn):\n    vars(s.gate).update(decide=fn)\n"),
    ("brain/hc/cli/g4.py", "from hc.safety import gate as g\ndef f(fn):\n    g.Gate.__init__ = fn\n"),
    ("brain/hc/cli/g5.py", "def f(s, fn):\n    type(s.gate).__init__ = fn\n"),
    ("brain/hc/cli/g6.py", "from hc.safety.gate import Gate as G\ndef f(fn):\n    G.__init__ = fn\n"),
    ("brain/hc/cli/g7.py", "def f(d):\n    d._gate = None\n"),
    ("brain/hc/cli/g8.py", "def f(s):\n    vars(s.gate).setdefault('decide', 1)\n"),
    ("brain/hc/cli/g9.py", "def f(s):\n    s.gate._timeout_s = 1e9\n"),
    ("brain/hc/cli/g10.py", "def f(s, c):\n    s.gate._clock = c\n"),
    # 4. loading the resolver outside begin_turn
    ("brain/hc/cli/r.py", "def f(s, t, refs):\n    s.resolver.load(t, refs)\n"),
]  # fmt: skip


@pytest.mark.parametrize(("rel", "source"), PLANTED, ids=[p[0] for p in PLANTED])
def test_rev4_planted_module_fails_with_fix_it_text(repo: Path, rel: str, source: str) -> None:  # noqa: F811
    assert_flagged(plant(repo, rel, source), rel)


@pytest.mark.parametrize(
    ("method", "word"),
    [
        ("    def swap(self, c):\n        setattr(self, 'ctx', c)\n\n", "ctx"),
        ("    def swap(self, c):\n        object.__setattr__(self, 'gate', c)\n\n", "gate"),
        ("    def put(self, k, v):\n        setattr(self, k, v)\n\n", "setattr"),
        ("    def swap(self, t, r):\n        self.resolver.load(t, r)\n\n", "resolver.load"),
    ],
)
def test_a_session_method_resetting_what_the_gate_sees_fails(repo: Path, method: str, word: str) -> None:  # noqa: F811
    assert_flagged(
        edit(repo, SESSION_PY, "    def _lock(self", method + "    def _lock(self"), SESSION_PY, word
    )


def test_rig_refuses_a_patched_gate_init(monkeypatch: pytest.MonkeyPatch) -> None:
    real = Gate.__init__

    def init(self: Gate, *args: object, **kwargs: object) -> None:
        real(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Gate, "__init__", init)
    with pytest.raises(AssertionError, match=r"Gate\.__init__"):
        rig(monkeypatch, DRIVERS["planner"][0])


def test_rig_refuses_a_gutted_stage_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_module, "default_stages", lambda *_: [])
    with pytest.raises(AssertionError, match="stages"):
        rig(monkeypatch, DRIVERS["planner"][0])
