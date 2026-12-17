"""F090 rev 2.1: `ClientPool.register_for_tests` is reachable only from tests/. Under brain/ the name may
appear only where it is defined (hc/providers/pool.py); production code gets clients from the pool."""

import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
NAME = "register_for_tests"
DEFINITION = re.compile(r"^\s*def register_for_tests\(")
HOME = "brain/hc/providers/pool.py"


def references(base: Path) -> list[str]:
    found = []
    for path in sorted((base / "brain").rglob("*.py")):
        rel = path.relative_to(base).as_posix()
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if NAME in line and not (rel == HOME and DEFINITION.match(line)):
                found.append(
                    f"{rel}:{no}: {NAME} is test-only. Fix: take the client from ClientPool "
                    "(Router client_factory=pool.client_factory); never register one under brain/"
                )
    return found


def test_no_production_reference() -> None:
    assert references(ROOT) == []
    assert any(DEFINITION.match(line) for line in (ROOT / HOME).read_text(encoding="utf-8").splitlines())


def test_a_reference_under_brain_is_caught(tmp_path: Path) -> None:
    (tmp_path / "brain/hc/providers").mkdir(parents=True)
    (tmp_path / HOME).write_text("def register_for_tests(client):\n    return client\n")
    (tmp_path / "brain/hc/providers/sneaky.py").write_text("from hc.providers.pool import ClientPool\n"
                                                           "ClientPool.register_for_tests(c)\n")  # fmt: skip
    (tmp_path / "brain/hc/session").mkdir(parents=True)
    (tmp_path / "brain/hc/session/x.py").write_text("f = getattr(pool, 'register_for_tests')\n")
    found = references(tmp_path)
    assert [f.split(":")[0] for f in found] == ["brain/hc/providers/sneaky.py", "brain/hc/session/x.py"]
    assert all("Fix:" in f for f in found)
