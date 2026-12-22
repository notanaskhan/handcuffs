"""F192 D6 (L34) and Rev 1 R5: the pinned UTS #39 confusables data. The checksum in the file, the code
constant, the sidecar and ADR 0061 agree; the loader refuses anything else at start (exit 10)."""

import hashlib
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

import hc.safety.confusables as confusables
import hc.safety.launch_rules as launch_rules
from hc.safety.hard_deny import RulesError
from hc.session import run_text as text
from hc.session.session import Session, build_session
from hc.session.stop import StopSwitch
from unit.safety.launch_support import FIXTURE

ROOT = Path(__file__).parents[3]
DATA = ROOT / "brain/hc/safety/unicode/confusables.txt"
PIN = ROOT / "brain/hc/safety/unicode/confusables.pin.toml"
ADR = ROOT / "docs/decisions/0061-any-app.md"


@pytest.fixture
def fresh() -> Iterator[None]:
    confusables.load.cache_clear()
    launch_rules.default_launch_rules.cache_clear()
    yield
    confusables.load.cache_clear()
    launch_rules.default_launch_rules.cache_clear()


def test_sha256_matches_the_record() -> None:
    data = DATA.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    pin = tomllib.loads(PIN.read_text(encoding="utf-8"))
    assert digest == confusables.SHA256 == pin["sha256"]
    assert len(data) == confusables.SIZE == pin["bytes"]
    assert pin["version"] == confusables.VERSION == "18.0.0"
    assert (
        pin["source"]
        == confusables.SOURCE
        == "https://www.unicode.org/Public/18.0.0/security/confusables.txt"
    )
    adr = ADR.read_text(encoding="utf-8")
    assert re.findall(r"\b[0-9a-f]{64}\b", adr.split("confusables", 1)[1]).count(digest) >= 1
    assert (
        (ROOT / "brain/hc/safety/unicode/LICENSE-UNICODE.txt")
        .read_text(encoding="utf-8")
        .startswith("UNICODE LICENSE V3")
    )


def test_version_header() -> None:
    head = DATA.read_text(encoding="utf-8").splitlines()[: confusables.HEADER_LINES]
    assert "# Version: 18.0.0" in head
    assert len(confusables.load()) == 6712  # the file's own `# total:` line


def _edited(data: bytes) -> bytes:
    """A same-size, well-formed edit (U+0441 maps to d instead of c): only the checksum can refuse it."""
    old = b"0441 ;\t0063 ;\tMA"
    assert data.count(old) == 1
    return data.replace(old, b"0441 ;\t0064 ;\tMA")


CASES = ("missing", "edited", "other-version", "malformed", "sidecar", "sidecar-version")


@pytest.mark.parametrize("case", CASES)
def test_loader_refuses(case: str, fresh: None, monkeypatch: pytest.MonkeyPatch) -> None:  # M19, M20
    data, pin = DATA.read_bytes(), PIN.read_text(encoding="utf-8")
    if case == "missing":

        def gone() -> bytes:
            raise FileNotFoundError("confusables.txt")

        monkeypatch.setattr(confusables, "_read_bytes", gone)
    elif case == "edited":  # one byte changed; constant and sidecar unchanged: the checksum refuses
        monkeypatch.setattr(confusables, "_read_bytes", lambda: _edited(data))
    elif case in (
        "other-version",
        "malformed",
    ):  # constant and sidecar follow the edit: only the content check
        old, new = (b"# Version: 18.0.0", b"# Version: 17.0.0") if case == "other-version" else (
            b"0441 ;\t0063 ;\tMA", b"0441 ;\t0063 ;\tXX")  # fmt: skip
        changed = data.replace(old, new)
        assert changed != data and len(changed) == len(data)
        digest = hashlib.sha256(changed).hexdigest()
        monkeypatch.setattr(confusables, "SHA256", digest)
        monkeypatch.setattr(confusables, "_read_bytes", lambda: changed)
        monkeypatch.setattr(
            confusables, "_read_pin", lambda: pin.replace(hashlib.sha256(data).hexdigest(), digest)
        )
    else:
        swapped = (pin.replace('version = "18.0.0"', 'version = "17.0.0"') if case == "sidecar-version"
                   else pin.replace(confusables.SHA256, "0" * 64))  # fmt: skip
        assert swapped != pin
        monkeypatch.setattr(confusables, "_read_pin", lambda: swapped)
    with pytest.raises(RulesError) as refused:
        confusables.load()
    if case == "edited":  # M19: the integrity pin itself refuses, not a format check
        assert "SHA-256" in str(refused.value)


def test_the_unpatched_loader_accepts_the_pinned_file(fresh: None) -> None:
    assert confusables.load()["\u0441"] == "c"


def test_broken_data_exits_like_broken_rules(fresh: None, monkeypatch: pytest.MonkeyPatch) -> None:  # M33
    """A session whose task never launches still refuses to start on a bad file (R5: loaded at start)."""
    monkeypatch.setattr(confusables, "_read_bytes", lambda: _edited(DATA.read_bytes()))
    built = build_session(target=FIXTURE, self_bundle_ids=frozenset(), emit=print, stop=StopSwitch(),
                          tickets=None)  # fmt: skip
    assert not isinstance(built, Session)
    assert built.code == text.EXIT_RULES == 10 and built.stderr == text.RULES_BROKEN


def test_good_data_starts_a_session(fresh: None) -> None:
    built = build_session(target=FIXTURE, self_bundle_ids=frozenset(), emit=print, stop=StopSwitch(),
                          tickets=None)  # fmt: skip
    assert isinstance(built, Session)
