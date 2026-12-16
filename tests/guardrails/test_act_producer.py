"""F019 guardrail: no client action is built, and hc.act sends nothing."""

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


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("act/dispatcher.py", "from hc.wire.codec import Act\n"),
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
    source = "from hc.wire.codec import ActResult, parse\nfrom hc.core.action import Action\n"
    assert plant(tmp_path, "act/dispatcher.py", source) == []
    assert plant(tmp_path, "wire/codec.py", "class Act: ...\nAct.model_validate\n") == []
