"""F029 Rev 2.1: `--app` names resolve through a static table of known apps (core/data/known_apps.json)."""

import json
from importlib.resources import files
from pathlib import Path

import pytest

from hc.core.apps import KnownApp, known_apps, known_target

ROOT = Path(__file__).parents[3]
REQUIRED = {
    "FixtureApp": "dev.hcfixture.FixtureApp",
    "TextEdit": "com.apple.TextEdit",
    "Notes": "com.apple.Notes",
    "Mail": "com.apple.mail",
    "Safari": "com.apple.Safari",
    "Finder": "com.apple.finder",
    "Terminal": "com.apple.Terminal",
}


def test_table_has_the_required_apps() -> None:
    table = {app.name: app.bundle_id for app in known_apps()}
    assert REQUIRED.items() <= table.items()


def test_fixture_app_id_matches_its_info_plist() -> None:
    plist = (ROOT / "app/Support/FixtureApp-Info.plist").read_text(encoding="utf-8")
    assert f"<string>{REQUIRED['FixtureApp']}</string>" in plist


def test_table_is_well_formed_and_unique() -> None:
    raw = json.loads(files("hc.core.data").joinpath("known_apps.json").read_text(encoding="utf-8"))
    names = [entry["name"] for entry in raw["apps"]]
    assert len({n.casefold() for n in names}) == len(names)
    assert all(set(entry) == {"name", "bundle_id"} for entry in raw["apps"])


@pytest.mark.parametrize("query", ["TextEdit", "textedit", "TEXTEDIT", "TextEdit "])
def test_names_match_exactly_or_case_folded(query: str) -> None:
    assert known_target(query) == KnownApp(name="TextEdit", bundle_id="com.apple.TextEdit")


def test_bundle_ids_are_accepted_directly() -> None:
    assert known_target("com.apple.Notes") == KnownApp(name="Notes", bundle_id="com.apple.Notes")
    other = KnownApp(name="org.example.Thing", bundle_id="org.example.Thing")
    assert known_target("org.example.Thing") == other


@pytest.mark.parametrize(
    "query",
    ["Text Edit", "notepad", "", "   ", "a" * 300, "Notes\x1b[31m", "com.apple.Notes\n", "x..y", ".x", 42],
)
def test_unknown_or_malformed_names_resolve_to_nothing(query: object) -> None:
    assert known_target(query) is None


def test_no_substring_or_fuzzy_matches() -> None:
    assert known_target("Note") is None
    assert known_target("Safar") is None
