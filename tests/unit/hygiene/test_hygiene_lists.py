"""F174 allow-list and deny-list parsing (contract §1.7, §1.8): guard rails report a line number only."""

import pytest

from hc.cli.hygiene import lists
from hc.cli.hygiene.gitproc import HygieneError


def test_valid_entries() -> None:
    entries = lists.parse_allow(
        "# header\n\nsecret.key  tests/unit/core/test_redact.py  fp:00000000000a  # fake keys\n"
        "path.local docs/x.md fp:0123456789ab # made-up example\n"
        "pii.email @author fp:0123456789ab # fake\n"
        "scan.large tests/* fp:00000000000b # fixtures\n"
    )
    assert [(e.rule, e.glob, e.fp) for e in entries] == [
        ("secret.key", "tests/unit/core/test_redact.py", "00000000000a"),
        ("path.local", "docs/x.md", "0123456789ab"),
        ("pii.email", "@author", "0123456789ab"),
        ("scan.large", "tests/*", "00000000000b"),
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
        "secret.key tests/a.py # r",  # F174 security LOW 3: every rule needs an fp
        "secret.assign tests/a.py # r",
        "scan.large tests/a.py # r",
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
    assert entry.matches("path.local", "tests/x.py", "0123456789ab")
    assert not entry.matches("path.local", "tests/unit/x.py", "0123456789ab")  # `*` stops at `/`
    assert not entry.matches("path.local", "tests/x.py", "ffffffffffff")
    assert not entry.matches("pii.email", "tests/x.py", "0123456789ab")
    assert not entry.matches("path.local", "docs/x.py", "0123456789ab")
    [deep] = lists.parse_allow("path.local tests/**/x?.py fp:0123456789ab # r\n")
    assert deep.matches("path.local", "tests/a/b/x1.py", "0123456789ab")
    assert not deep.matches("path.local", "tests/a/b/x/1.py", "0123456789ab")
    [lit] = lists.parse_allow("path.local docs/a[1].md fp:0123456789ab # r\n")
    assert lit.matches("path.local", "docs/a[1].md", "0123456789ab")
    assert not lit.matches("path.local", "docs/a1.md", "0123456789ab")


def test_deny_names() -> None:
    assert lists.parse_deny("# c\n\n Zorblax Quentworth \nAbe\n") == ["Zorblax Quentworth", "Abe"]
    with pytest.raises(HygieneError) as err:
        lists.parse_deny("Zorblax\nAb\n")
    assert "line 2" in str(err.value) and "Ab" not in str(err.value)
