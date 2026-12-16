"""F040 guardrail: hc/act/observe.py is the only builder of a wire observe request."""

from pathlib import Path

import pytest

from guardrails.observe_producer import EXEMPT, PRODUCER, violations

ROOT = Path(__file__).parents[2]


def test_real_tree_is_clean() -> None:
    assert violations(ROOT / "brain/hc") == []
    assert (ROOT / "brain/hc" / PRODUCER).is_file()


def test_exemptions_are_exact_paths() -> None:
    assert frozenset({"act/observe.py", "wire/codec.py", "wire/observe.py"}) == EXEMPT


def plant(tmp_path: Path, rel: str, source: str) -> list[str]:
    hc = tmp_path / "hc"
    path = hc / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    return violations(hc)


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("act/dispatcher.py", "from hc.wire.codec import Observe\n"),
        ("session/x.py", "from hc.wire.codec import Observe as O\n"),
        ("observe/x.py", "from hc.wire.observe import ObserveBody\n"),
        ("lang/x.py", "from hc.wire.codec import *\n"),
        ("lang/y.py", "from hc.wire.observe import *\n"),
        ("lang/z.py", "from hc.wire import *\n"),
        ("core/x.py", "import hc.wire.codec as c\nc.Observe.model_validate({})\n"),
        ("act/x.py", "from hc.wire import observe\nobserve.ObserveBody.model_construct()\n"),
        ("prompts/x.py", "import hc.wire.codec as c\ngetattr(c, 'Observe')\n"),
        ("server/x.py", "import hc.wire.observe as o\ngetattr(o, 'ObserveBody')\n"),
        ("planner/p.py", "from ..wire.codec import Observe\n"),
        ("wire/other.py", "from .codec import Observe\n"),
        ("wire/__init__.py", "from .observe import ObserveBody\n"),
        ("act/observe_copy.py", "from hc.wire.codec import Observe\n"),
        ("observe.py", "from hc.wire.codec import Observe\n"),
        ("session/m.py", "msg = {'v': 1, 'type': 'observe', 'body': {}}\n"),
        ("session/n.py", "from hc.wire.codec import parse\nparse(dict(type='observe'))\n"),
        ("server/o.py", 'def f(Message):\n    return Message(type="observe")\n'),
        ("act/dispatcher.py", 'x = {"type": "observe"}\n'),
    ],
)
def test_planted_violations_are_caught(tmp_path: Path, rel: str, source: str) -> None:
    assert plant(tmp_path, rel, source)


def test_negative_control(tmp_path: Path) -> None:
    producer = (
        "from hc.wire.codec import Observe\nfrom hc.wire.observe import ObserveBody\nObserve.model_validate\n"
    )
    assert plant(tmp_path, "act/observe.py", producer) == []
    assert (
        plant(tmp_path, "wire/codec.py", "from hc.wire.observe import ObserveBody\nclass Observe: ...\n")
        == []
    )
    assert plant(tmp_path, "act/observe.py", "x = dict(type='observe')\n") == []
    kinds = "a = {'type': 'observation'}\nb = {'kind': 'observe'}\nc = dict(type='act')\nd = 'observe'\n"
    assert plant(tmp_path, "telemetry/t.py", kinds) == []
    other = "from hc.wire.codec import Observation\nfrom hc.wire.observe import ObservationBody, Element\n"
    assert plant(tmp_path, "observe/table2.py", other) == []
