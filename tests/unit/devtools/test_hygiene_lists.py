"""F174 allow-list and deny-list parsing (contract §1.7, §1.8): guard rails report a line number only."""

import pytest

from hc.devtools.hygiene import lists
from hc.devtools.hygiene.gitproc import HygieneError


def test_valid_entries() -> None:
    entries = lists.parse_allow(
        "# header\n\nsecret.key  tests/unit/core/test_redact.py  # fake keys\n"
        "path.local docs/x.md fp:0123456789ab # made-up example\n"
        "pii.email @author fp:0123456789ab # fake\n"
        "scan.large tests/* # fixtures\n"
    )
    assert [(e.rule, e.glob, e.fp) for e in entries] == [
        ("secret.key", "tests/unit/core/test_redact.py", None),
        ("path.local", "docs/x.md", "0123456789ab"),
        ("pii.email", "@author", "0123456789ab"),
        ("scan.large", "tests/*", None),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "secret.key tests/a.py",  # no reason
        "secret.key tests/a.py #   ",  # empty reason
        "* tests/a.py # r",
        "secret.* tests/a.py # r",
        "secret tests/a.py # r",
        "secret.key * # r",
        "secret.key ** # r",
        "secret.key **/* # r",
        "secret.key */* # r",
        "secret.key *.py # r",
        "secret.key **/*.py # r",
        "secret.key /abs/x # r",
        "pii.email docs/a.md # r",
        "pii.name docs/a.md # r",
        "path.local docs/a.md # r",
        "secret.key @author # r",
        "secret.key docs/a.md fp:XYZ # r",
        "secret.key docs/a.md fp:0123456789AB # r",
        "secret.key # r",
    ],
)
def test_guard_rails(line: str) -> None:
    with pytest.raises(HygieneError) as err:
        lists.parse_allow(f"# ok\n{line}\n")
    assert "line 2" in str(err.value)
    assert "tests/a.py" not in str(err.value) and "docs/a.md" not in str(err.value)


def test_matching() -> None:
    [entry] = lists.parse_allow("path.local tests/* fp:0123456789ab # r\n")
    assert entry.matches("path.local", "tests/unit/x.py", "0123456789ab")
    assert not entry.matches("path.local", "tests/unit/x.py", "ffffffffffff")
    assert not entry.matches("pii.email", "tests/unit/x.py", "0123456789ab")
    assert not entry.matches("path.local", "docs/x.py", "0123456789ab")


def test_deny_names() -> None:
    assert lists.parse_deny("# c\n\n Zorblax Quentworth \nAbe\n") == ["Zorblax Quentworth", "Abe"]
    with pytest.raises(HygieneError) as err:
        lists.parse_deny("Zorblax\nAb\n")
    assert "line 2" in str(err.value) and "Ab" not in str(err.value)
