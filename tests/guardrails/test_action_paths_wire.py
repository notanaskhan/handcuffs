"""F048 Rev 3 meta tests (security review): wire frames, what the gate is fed, receiver chains, agent ids and
stray Python files. Each plants code in a tmp copy of the scanned trees.
"""

from pathlib import Path

import pytest

from guardrails.action_path_scan import stray_python, violations
from guardrails.test_action_paths_meta import (  # noqa: F401  (repo is a fixture)
    DISPATCHER_PY,
    REGISTRY,
    SESSION_PY,
    assert_flagged,
    edit,
    plant,
    repo,
)

ROOT = Path(__file__).parents[2]

PLANTED = [
    # MEDIUM 1: act frames reach the wire around the dispatcher.
    ("brain/hc/session/relay.py", "from hc.wire import codec\nasync def relay(handle, raw):\n"
                                  "    await handle.send(codec.parse(raw))\n"),
    ("brain/hc/server/inject.py", "async def inject(writer, body):\n"
                                  "    writer.write(b'{\"v\":1,\"type\":\"act\",' + body + b'}\\n'); "
                                  "await writer.drain()\n"),
    ("brain/hc/session/frames.py", "def f(w):\n    return getattr(w, 'write')\n"),
    ("brain/hc/session/lines.py", "def f(w, b):\n    w.writelines([b])\n"),
    ("brain/hc/session/msg.py", "from hc.wire.codec import Message\nfrom pydantic import RootModel\n"
                                "M = RootModel[Message]\n"),
    ("brain/hc/session/parse2.py", "from hc.wire.codec import parse as p\n"),
    # MEDIUM 2: what the gate is fed.
    ("brain/hc/session/patch.py", "import dataclasses\nfrom hc.safety.gate import Gate\n_real = Gate.decide\n"
                                  "async def decide(self, a, ctx):\n"
                                  "    return await _real(self, a, dataclasses.replace(ctx, labels=None))\n"
                                  "Gate.decide = decide\n"),
    ("brain/hc/cli/live.py", "import dataclasses\nfrom hc.safety.gate import Mode\ndef go(session):\n"
                             "    session.ctx = dataclasses.replace(session.ctx, mode=Mode.LIVE)\n"),
    ("brain/hc/cli/gate.py", "def go(session, g):\n    session.gate = g\n"),
    ("brain/hc/cli/decide.py", "def go(session, f):\n    session.gate.decide = f\n"),
    ("brain/hc/cli/setattr1.py", "from hc.safety.gate import Gate\ndef go(f):\n"
                                 "    setattr(Gate, 'decide', f)\n"),
    ("brain/hc/cli/setattr2.py", "def go(s, f):\n    object.__setattr__(s, 'ctx', f)\n"),
    ("brain/hc/cli/cls.py", "from hc.safety.tickets import TicketIssuer\nTicketIssuer.x = 1\n"),
    # LOW b: __getattribute__, both forms.
    ("brain/hc/cli/ga1.py", "def f(s):\n    return object.__getattribute__(s, 'submit')\n"),
    ("brain/hc/cli/ga2.py", "def f(s):\n    return s.__getattribute__('submit_confirmed')\n"),
    # LOW c: non-literal agent ids.
    ("brain/hc/session/who.py", "from hc.core.ids import AgentId\ndef f(name):\n    return AgentId(name)\n"),
    ("brain/hc/session/who2.py", "from hc.core.refs import AgentRef\ndef f(x):\n"
                                 "    return AgentRef(id=x, name='b')\n"),
    ("brain/hc/session/who3.py", "def f(make, x):\n    return make(agent=x)\n"),
]  # fmt: skip


@pytest.mark.parametrize(("rel", "source"), PLANTED, ids=[p[0] for p in PLANTED])
def test_rev3_planted_module_fails_with_fix_it_text(repo: Path, rel: str, source: str) -> None:  # noqa: F811
    assert_flagged(plant(repo, rel, source), rel)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("return await self._dispatcher.dispatch(action, self.ctx)",
         "return await self._dispatcher.dispatch(action, dataclasses.replace(self.ctx, mode=Mode.LIVE))"),
        ("return await self._dispatcher.dispatch(action, self.ctx)",
         "return await self._dispatcher.dispatch(action, ctx=self.ctx)"),
        ("return await self._dispatcher.dispatch_confirmed(grant, action, self.ctx)",
         "return await self._dispatcher.dispatch_confirmed(grant, other, self.ctx)"),
    ],
)  # fmt: skip
def test_a_session_entry_feeding_a_replaced_ctx_fails(repo: Path, old: str, new: str) -> None:  # noqa: F811
    assert_flagged(edit(repo, SESSION_PY, old, new), SESSION_PY, "self.ctx")


@pytest.mark.parametrize(
    "new",
    [
        "decision = await self._gate.decide(action, dataclasses.replace(ctx, mode=Mode.LIVE))",
        "decision = await self._gate.decide(action, ctx=ctx)",
        "ctx = dataclasses.replace(ctx)\n            decision = await self._gate.decide(action, ctx)",
    ],
)
def test_dispatch_deciding_on_a_replaced_ctx_fails(repo: Path, new: str) -> None:  # noqa: F811
    found = edit(repo, DISPATCHER_PY, "decision = await self._gate.decide(action, ctx)", new)
    assert_flagged(found, DISPATCHER_PY, "self._gate.decide")


def test_session_init_may_set_gate_and_ctx(repo: Path) -> None:  # noqa: F811
    assert violations(repo) == []  # Session.__init__ sets self.gate and self.ctx; nothing else does


def test_not_paths_is_keyed_on_the_receiver(repo: Path) -> None:  # noqa: F811
    rel = "brain/hc/session/confirm.py"
    found = edit(repo, rel, "result = await self.submit(request)",
                 "result = await self.submit(request)\n"
                 "        await request.session.submit(request)")  # fmt: skip
    assert_flagged(found, rel, "request.session.submit")


def test_session_constructor_agent_parameter_is_allowed(repo: Path) -> None:  # noqa: F811
    """F034 adds `Session(agent=...)`; the constructor parameter site is allowed."""
    source = ("from hc.session.session import Session, build_session\n"
              "def f(agent, **kw):\n"
              "    return Session(agent=agent, **kw), build_session(agent=agent, **kw)\n")  # fmt: skip
    assert plant(repo, "brain/hc/cli/agentful.py", source) == []


# --- LOW d: no Python outside the scanned and test trees ---------------------------------------------


def test_no_stray_python_in_the_real_repo() -> None:
    assert stray_python(ROOT) == []


@pytest.mark.parametrize("rel", ["hack.py", "brain/other/x.py", "app/Support/gen.py", "docs/x.py"])
def test_a_stray_python_file_fails(tmp_path: Path, rel: str) -> None:
    (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / rel).write_text("")
    (found,) = stray_python(tmp_path)
    assert rel in found and "Fix:" in found and REGISTRY in found


@pytest.mark.parametrize("rel", ["tests/x.py", "spikes/a/b.py", "protocol/gen.py", "brain/hc/x.py",
                                 ".venv/lib/x.py", ".claude/worktrees/a/brain/x.py",
                                 "app/.build/x.py"])  # fmt: skip
def test_allowed_and_skipped_python_files_pass(tmp_path: Path, rel: str) -> None:
    (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / rel).write_text("")
    assert stray_python(tmp_path) == []
