"""F136 guardrails: `arm_result` opens no act path (tests/guardrails/arm_path.py). Planted-code meta tests
copy brain/hc to a temp dir and must each be flagged with fix-it text."""

import dataclasses
import shutil
from pathlib import Path

import pytest

from guardrails.arm_path import all_problems, exchange_isolation, outcome_sites, request_callers
from hc.session.arming import ArmOutcome

HC = Path(__file__).parents[2] / "brain/hc"


def test_real_tree_is_clean() -> None:
    assert all_problems(HC) == []


def test_arm_outcome_is_a_frozen_slotted_dataclass() -> None:
    assert dataclasses.is_dataclass(ArmOutcome)
    params = ArmOutcome.__dataclass_params__  # type: ignore[attr-defined]
    assert params.frozen and hasattr(ArmOutcome, "__slots__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        ArmOutcome(False, "timeout").armed = True  # type: ignore[misc]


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


PLANTED = [
    ("cli/x.py", "from hc.wire.codec import ArmResult\nasync def on(session, m):\n"
                 "    if isinstance(m, ArmResult):\n        await session.submit(m)\n", "ArmResult"),
    ("cli/y.py", "def f(m):\n    return getattr(m, 'ArmResult')\n", "ArmResult"),
    ("cli/link2.py", "from hc.wire.codec import Arm\ndef f(**kw):\n    return Arm(**kw)\n", "disarm_message"),
    ("session/z.py", "import hc.wire.codec as c\ndef f(**kw):\n    return c.Disarm(**kw)\n",
     "disarm_message"),
    ("cli/run2.py", "from hc.session.arming import ArmExchange\nasync def go(ex: ArmExchange, s, h):\n"
                    "    return await ex.request(s, h)\n", "REQUEST_CALLERS"),
    ("cli/run3.py", "from hc.session import arming\nasync def go(ex, s, h):\n"
                    "    return await getattr(ex, 'request')(s, h)\n", "REQUEST_CALLERS"),
    ("session/a.py", "from hc.session.arming import ArmOutcome\ndef f(ok):\n"
                     "    return ArmOutcome(ok, None)\n",
     "literal False"),
    ("session/b.py", "from hc.session.arming import ArmOutcome\ndef f(r):\n"
                     "    return ArmOutcome(armed=r.status == 'armed', reason=None)\n", "literal False"),
    ("session/c.py", "import dataclasses\nfrom hc.session.arming import ArmOutcome\ndef f(o: ArmOutcome):\n"
                     "    return dataclasses.replace(o, armed=True)\n", "literal False"),
    ("session/d.py", "from hc.session.arming import ArmOutcome\ndef f():\n"
                     "    return ArmOutcome(True, None)\n",
     "exactly once"),
    ("session/e.py", "from hc.session.arming import ArmOutcome\ndef f(o):\n"
                     "    object.__setattr__(o, 'armed', True)\n", "literal False"),
    ("session/g.py", "from hc.session.arming import ArmOutcome\ndef f(a):\n    return ArmOutcome(*a)\n",
     "literal False"),
    # F036 (F136 security review d): a module that only imports the arming module still gets the copier check.
    ("session/h.py", "import copy\nfrom hc.session import arming\ndef f(o):\n    return copy.copy(o)\n",
     "literal False"),
    ("session/i.py", "from hc.session import arming\ndef f(o):\n    setattr(o, 'armed', True)\n",
     "literal False"),
    ("session/j.py", "import hc.session.arming\nimport dataclasses\ndef f(o):\n"
                     "    return dataclasses.replace(o, armed=True)\n", "literal False"),
    ("session/k.py", "from hc.session.arming import ArmExchange\ndef f(o):\n"
                     "    object.__setattr__(o, 'armed', True)\n", "literal False"),
]  # fmt: skip


@pytest.mark.parametrize(("rel", "source", "fix"), PLANTED, ids=[p[0] for p in PLANTED])
def test_planted_code_is_flagged_with_fix_it_text(tree: Path, rel: str, source: str, fix: str) -> None:
    plant(tree, rel, source)
    problems = all_problems(tree)
    assert problems, rel
    assert any(rel in p or "exactly once" in p for p in problems)
    assert any("Fix" in p and fix in p for p in problems), problems


@pytest.mark.parametrize(
    "source",
    ["from hc.act.dispatcher import Dispatcher\n", "import hc.safety.gate\n",
     "from hc.session import session\n", "def f(s):\n    s._dispatcher._armed = lambda: True\n",
     "def f(t, d):\n    return t.issue(d)\n"],
)  # fmt: skip
def test_the_exchange_may_not_reach_the_act_side(tree: Path, source: str) -> None:
    plant(tree, "session/arming.py", source, append=True)
    assert exchange_isolation(tree)


def test_a_second_armed_site_inside_the_exchange_is_flagged(tree: Path) -> None:
    plant(tree, "session/arming.py", "def sneaky():\n    return ArmOutcome(True, None)\n", append=True)
    assert any("exactly once" in p for p in outcome_sites(tree))


def test_an_unrelated_request_call_is_not_flagged(tree: Path) -> None:
    plant(tree, "providers/h.py", "async def f(client):\n    return await client.request('GET', 'x')\n")
    assert request_callers(tree) == []


def test_arm_is_called_only_by_arm_live(tree: Path) -> None:
    """Evaluator LOW: the one request site `_arm` is reached only through `arm_live`."""
    plant(tree, "session/live_arm.py", "async def sneaky(run, peer, tap):\n    return await _arm(run, peer, tap)\n",
          append=True)  # fmt: skip
    assert any("_arm" in p and "arm_live" in p for p in all_problems(tree)), all_problems(tree)


def test_arm_referenced_from_another_module_is_flagged(tree: Path) -> None:
    plant(
        tree,
        "cli/z.py",
        "from hc.session.live_arm import _arm\nasync def go(*a):\n    return await _arm(*a)\n",
    )
    assert any("_arm" in p and "arm_live" in p for p in all_problems(tree)), all_problems(tree)
