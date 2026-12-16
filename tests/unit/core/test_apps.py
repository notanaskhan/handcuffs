"""F028: target app resolution (docs/sprints/F028.md)."""

from typing import Any

import pytest

from hc.core.apps import AmbiguousApp, AppResolutionError, NotRunning, RunningApp, resolve
from hc.core.claims import ClaimRegistry
from hc.core.ids import AgentId
from hc.core.refs import AgentRef

NOTES = RunningApp(bundle_id="com.apple.Notes", pid=10, name="Notes")
STICKY = RunningApp(bundle_id="com.apple.Stickies", pid=11, name="Sticky Notes")
VSCODE = RunningApp(bundle_id="com.microsoft.VSCode", pid=12, name="Visual Studio Code")
XCODE = RunningApp(bundle_id="com.apple.dt.Xcode", pid=13, name="Xcode")
SAFARI = RunningApp(bundle_id="com.apple.Safari", pid=14, name="Safari Browser")
RUNNING = [NOTES, STICKY, VSCODE, XCODE, SAFARI]


@pytest.mark.parametrize("query", ["notes", "NOTES", "  Notes ", "com.apple.notes", "COM.APPLE.NOTES"])
def test_case_insensitive_exact_matches(query: str) -> None:
    ref = resolve(query, RUNNING)
    assert (ref.bundle_id, ref.pid) == ("com.apple.Notes", 10)


def test_result_is_claimable_by_bundle_id() -> None:
    reg = ClaimRegistry()
    reg.claim(AgentRef(id=AgentId("agt_a"), name="A"), resolve("notes", RUNNING))
    assert reg.claimed_app("com.apple.Notes") is not None


def test_two_substring_matches_are_ambiguous_and_listed_sorted() -> None:
    with pytest.raises(AmbiguousApp) as info:
        resolve("code", RUNNING)
    assert [a.bundle_id for a in info.value.candidates] == ["com.microsoft.VSCode", "com.apple.dt.Xcode"]
    message = str(info.value)
    assert "Visual Studio Code (com.microsoft.VSCode)" in message and "Xcode (com.apple.dt.Xcode)" in message


def test_exact_beats_substring() -> None:
    assert resolve("Xcode", RUNNING).bundle_id == "com.apple.dt.Xcode"
    assert resolve("Notes", RUNNING).bundle_id == "com.apple.Notes"


def test_two_apps_with_the_same_name_are_ambiguous() -> None:
    other = RunningApp(bundle_id="com.example.Notes", pid=20, name="Notes")
    with pytest.raises(AmbiguousApp):
        resolve("notes", [NOTES, other])


def test_not_running_suggests_launch() -> None:
    with pytest.raises(NotRunning) as info:
        resolve("Pages", RUNNING)
    assert 'launch "Pages"' in str(info.value)
    assert isinstance(info.value, AppResolutionError) and isinstance(info.value, LookupError)


def test_bundle_last_component_matches() -> None:
    assert resolve("safari", RUNNING).bundle_id == "com.apple.Safari"


def test_casefold_matches_sharp_s() -> None:
    strasse = RunningApp(bundle_id="de.example.strasse", pid=30, name="Straße")
    assert resolve("STRASSE", [strasse]).pid == 30


@pytest.mark.parametrize("bad", ["", "  ", "x" * 256, "no\nte", "\u202enotes", "a\u2028b"])
def test_bad_queries_are_value_errors(bad: str) -> None:
    with pytest.raises(ValueError):
        resolve(bad, RUNNING)


@pytest.mark.parametrize("bad", [None, 1, b"notes"])
def test_non_string_query_is_a_type_error(bad: Any) -> None:
    with pytest.raises(TypeError):
        resolve(bad, RUNNING)


def test_running_list_is_type_checked() -> None:
    with pytest.raises(TypeError):
        resolve("notes", ["com.apple.Notes"])  # type: ignore[list-item]


def test_query_is_quoted_safely_in_messages() -> None:
    with pytest.raises(NotRunning) as info:
        resolve('evil" app', RUNNING)
    assert 'launch "evil\\" app"' in str(info.value)
