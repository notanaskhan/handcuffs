"""F019/F037 guardrail: only the dispatcher builds a client action, from a GateTicket; act sends nothing."""

from pathlib import Path

import pytest

from guardrails.act_producer import violations

ROOT = Path(__file__).parents[2]


def test_real_tree_is_clean() -> None:
    assert violations(ROOT / "brain/hc") == []


def plant(tmp_path: Path, rel: str, source: str) -> list[str]:
    hc = tmp_path / "hc"
    path = hc / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    return violations(hc)


TICKET_FN = (
    "from hc.wire.codec import Act\nfrom hc.safety.tickets import GateTicket\n"
    "def _act_from_ticket(t: GateTicket):\n"
)


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("act/dispatcher.py", "from hc.wire.codec import Act\ndef f(t):\n    return Act(**t)\n"),
        ("act/dispatcher.py", "from hc.wire.codec import Act\nA = Act\n"),
        ("act/dispatcher.py", TICKET_FN + "    return Act.model_construct()\n"),
        ("act/dispatcher.py", TICKET_FN + "    return t.model_copy()\n"),
        ("act/dispatcher.py", "from hc.wire.codec import parse\n"),
        ("act/dispatcher.py", "from hc.wire import codec\ncodec.parse('{}')\n"),
        ("session/x.py", "from pydantic import TypeAdapter\n"),
        ("safety/x.py", "import pydantic\npydantic.TypeAdapter(int)\n"),
        ("act/dispatcher.py", "import hc.wire.codec as c\ngetattr(c, 'Act')\n"),
        ("observe/x.py", "from hc.wire.codec import Act as A\n"),
        ("safety/x.py", "from hc.wire.act import ActBody\n"),
        ("lang/x.py", "from hc.wire.codec import *\n"),
        ("core/x.py", "import hc.wire.codec as c\nc.Act.model_validate({})\n"),
        ("act/x.py", "from hc.wire import act\nact.ActBody.model_construct()\n"),
        ("act/y.py", "from hc.wire import codec\ncodec.Act.model_copy\n"),
        ("prompts/x.py", "import hc.wire.codec as c\ngetattr(c, 'Act')\n"),
        ("act/z.py", "from hc.server.server import BrainServer\n"),
        ("act/w.py", "import hc.server\n"),
        ("act/v.py", "from hc.wire.codec import dump\n"),
        ("act/u.py", "def f(w):\n    w.write(b'x')\n"),
        ("act/t.py", "async def f(s, m):\n    await s.send(m)\n"),
        ("act/s.py", "async def f(w):\n    await w.drain()\n"),
        ("planner/p.py", "from ..wire.codec import Act\n"),
        ("wire/other.py", "from .codec import Act\n"),
        ("act/r.py", "from hc.wire import codec\ncodec.dump(1)\n"),
        ("act/q.py", "def f(w):\n    getattr(w, 'send')(1)\n"),
        ("act/o.py", "from hc import server\n"),
        ("act/n.py", "from .. import server\n"),
    ],
)
def test_planted_violations_are_caught(tmp_path: Path, rel: str, source: str) -> None:
    assert plant(tmp_path, rel, source)


def test_negative_control(tmp_path: Path) -> None:
    source = "from hc.wire.codec import ActResult\nfrom hc.core.action import Action\n"
    assert plant(tmp_path, "act/dispatcher.py", source) == []
    assert plant(tmp_path, "wire/codec.py", "class Act: ...\nAct.model_validate\n") == []


def test_dispatcher_may_build_an_act_only_inside_a_gate_ticket_function(tmp_path: Path) -> None:
    ok = TICKET_FN + "    return Act(body=ActBody.model_validate(t.body()))\n"
    ok = ok.replace("import Act\n", "import Act\nfrom hc.wire.act import ActBody\n")
    assert plant(tmp_path / "a", "act/dispatcher.py", ok) == []
    assert plant(tmp_path / "b", "act/other.py", ok)  # any other module is still refused
    assert plant(tmp_path / "c", "wire/codec.py", "from pydantic import TypeAdapter\n") == []
    bypass = "from hc.wire.codec import Act\nfrom hc.safety.tickets import GateTicket\n"
    bypass += "def g(t: GateTicket, raw: dict):\n    return Act(**raw)\n"
    assert plant(tmp_path / "f", "act/dispatcher.py", bypass)  # an annotation alone is not enough
    nested = (
        TICKET_FN.replace("def _act_from_ticket", "class K:\n  def _act_from_ticket") + "      return Act()\n"
    )
    assert plant(tmp_path / "g", "act/dispatcher.py", nested)  # a method of that name doesn't count
    typed = "from hc.wire.codec import Act\nx: Act | None = None\ndef g(a: Act) -> Act:\n    return a\n"
    assert plant(tmp_path / "d", "act/dispatcher.py", typed) == []
    assert plant(tmp_path / "e", "act/dispatcher.py", typed + "y: Act = Act()\n")  # the call is not a type
