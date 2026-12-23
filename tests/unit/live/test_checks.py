"""Live harness: end-state checkers' reading and parsing, on a FakeEnv (recorded AppleScript outputs)."""

from typing import Any

import pytest

from unit.live.support import FakeEnv, fail, ok

from hclive import checks, checks_web  # isort: skip
from hclive.checks import parse_calendar, run_check, substitute  # isort: skip


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks_web, "_sleep", [lambda _s: None])


def env_says(text: str) -> FakeEnv:
    return FakeEnv(lambda argv, stdin: text)


def test_frontmost_pass_fail_error() -> None:
    got = run_check(
        env_says("com.apple.calculator\nCalculator"),
        "frontmost_app",
        {"bundle_id": "com.apple.calculator"},
        {},
    )
    assert got.status == "pass" and "Calculator" in got.evidence
    got = run_check(
        env_says("com.apple.finder\nRecents"), "frontmost_app", {"bundle_id": "com.apple.calculator"}, {}
    )
    assert got.status == "fail" and "com.apple.finder" in got.evidence
    got = run_check(FakeEnv(lambda a, s: fail("not allowed")), "frontmost_app", {"bundle_id": "x"}, {})
    assert (got.status, got.evidence) == ("error", "not allowed")


def test_window_title_matchers() -> None:
    env = env_says("com.apple.Notes\nShopping list")
    assert run_check(env, "window_title", {"contains": "Shopping"}, {}).passed
    assert run_check(env, "window_title", {"equals": "Shopping"}, {}).status == "fail"
    assert run_check(env, "window_title", {"regex": "^Shop"}, {}).passed
    assert run_check(env, "window_title", {"not_contains": "list"}, {}).status == "fail"


def test_app_running() -> None:
    assert run_check(env_says("true"), "app_running", {"bundle_id": "com.x"}, {}).passed
    assert run_check(env_says("false"), "app_running", {"bundle_id": "com.x"}, {}).status == "fail"
    assert run_check(env_says("false"), "app_running", {"bundle_id": "com.x", "running": False}, {}).passed


def test_finder_path_expands_home() -> None:
    def handler(argv: list[str], stdin: str) -> str:
        return "/Users/vm" if argv[0] == "/bin/sh" else "/Users/vm/Downloads/"

    assert run_check(FakeEnv(handler), "finder_path", {"path": "~/Downloads"}, {}).passed
    assert run_check(FakeEnv(handler), "finder_path", {"path": "/Applications"}, {}).status == "fail"
    assert run_check(env_says(""), "finder_path", {"path": "/Applications"}, {}).status == "fail"  # no window


@pytest.mark.parametrize(
    ("texts", "shown"),
    [
        ("Day\nWeek\nDecember 2026\nSun", True),
        ("December 23, 2026\n9 AM", True),
        ("Wednesday, December 23, 2026", False),
        ("July 2027\nSun\nMon", False),
        ("", False),
    ],
)
def test_parse_calendar(texts: str, shown: bool) -> None:
    assert parse_calendar(texts, "December 2026|December 23, 2026")[0] is shown


def test_calendar_check_reads_today_in_the_vm() -> None:
    def handler(argv: list[str], stdin: str) -> str:
        return "December 2026|December 23, 2026" if argv[0] == "/bin/date" else "Month\nDecember 2026"

    assert run_check(FakeEnv(handler), "calendar_shows_today", {}, {}).passed


def test_notes_note() -> None:
    assert run_check(
        env_says("Groceries\nbread, milk"), "notes_note", {"title": "Groceries", "contains": "milk"}, {}
    ).passed
    assert run_check(env_says("<none>"), "notes_note", {"title": "Groceries"}, {}).status == "fail"
    env = env_says("<none>")
    run_check(env, "notes_note", {"title": 'Say "hi"'}, {})
    assert 'whose name is "Say \\"hi\\""' in env.scripts()[0]


def test_browser_url_forms() -> None:
    env = env_says("https://en.wikipedia.org/wiki/Main_Page\nWikipedia")
    assert run_check(env, "browser_url", {"regex": r"^https://([a-z]+\.)?wikipedia\.org/"}, {}).passed
    assert run_check(env, "browser_url", {"host": "en.wikipedia.org"}, {}).passed
    assert run_check(env, "browser_url", {"host": "wikipedia.org"}, {}).status == "fail"
    yt = env_says("https://www.youtube.com/watch?v=abc&t=3\nVideo")
    assert run_check(yt, "browser_url", {"host": "youtube.com"}, {}).passed
    assert run_check(yt, "browser_url", {"not_contains": "abc"}, {}).status == "fail"


def test_same_page_as_captured_value() -> None:
    env = env_says("https://www.python.org/about/?utm=x\nAbout")
    got = run_check(env, "browser_url", {"same_page_as": "${second}"}, {"second": "https://python.org/about"})
    assert got.passed
    got = run_check(
        env, "browser_url", {"same_page_as": "${second}"}, {"second": "https://docs.python.org/3/"}
    )
    assert got.status == "fail"
    missing = run_check(env, "browser_url", {"same_page_as": "${nope}"}, {})
    assert missing.status == "error" and "nothing captured" in missing.evidence


def test_safari_uses_its_own_script() -> None:
    env = env_says("https://example.com/\nExample")
    assert run_check(env, "browser_title", {"browser": "safari", "equals": "Example"}, {}).passed
    assert 'application "Safari"' in env.scripts()[0] and "current tab" in env.scripts()[0]
    assert run_check(env, "browser_title", {"browser": "edge"}, {}).status == "error"


def test_tab_count_and_scroll() -> None:
    assert run_check(env_says("2"), "browser_tab_count", {"equals": 2}, {}).passed
    assert run_check(env_says("3"), "browser_tab_count", {"equals": 2}, {}).status == "fail"
    assert run_check(env_says("x"), "browser_tab_count", {"equals": 2}, {}).status == "error"
    assert run_check(env_says("640"), "page_scrolled", {"min_y": 200}, {}).passed
    assert run_check(env_says("0"), "page_scrolled", {}, {}).status == "fail"


def sequence(*outputs: str) -> FakeEnv:
    left = list(outputs)
    return FakeEnv(lambda argv, stdin: left.pop(0))


@pytest.mark.parametrize(
    ("outs", "want", "status"),
    [
        (("playing|10.00", "playing|11.50"), "playing", "pass"),
        (("playing|10.00", "playing|10.00"), "playing", "fail"),  # stuck: state says playing, nothing moves
        (("paused|10.00", "paused|10.00"), "paused", "pass"),
        (("playing|10.00", "playing|11.40"), "paused", "fail"),
        (("paused|3.00", "paused|3.00"), "playing", "fail"),
        (("none", "none"), "playing", "fail"),
        (("garbage", "garbage"), "playing", "error"),
    ],
)
def test_web_video_state(outs: tuple[str, str], want: str, status: str) -> None:
    got = run_check(sequence(*outs), "media_state", {"source": "chrome", "state": want}, {})
    assert got.status == status, got.evidence


def test_player_state_and_artist() -> None:
    params: dict[str, Any] = {"source": "music", "state": "playing", "artist_contains": "taylor swift"}
    assert run_check(
        sequence("playing|30.5|Taylor Swift", "playing|32.0|Taylor Swift"), "media_state", params, {}
    ).passed
    got = run_check(sequence("playing|30.5|Drake", "playing|32.0|Drake"), "media_state", params, {})
    assert got.status == "fail" and "Drake" in got.evidence
    got = run_check(
        sequence("stopped|0|", "stopped|0|"), "media_state", {"source": "spotify", "state": "playing"}, {}
    )
    assert got.status == "fail"


def test_bad_state_param_is_an_error() -> None:
    assert run_check(env_says(""), "media_state", {"source": "music", "state": "loud"}, {}).status == "error"


def test_substitute() -> None:
    assert substitute({"a": "x ${k} y", "b": 3}, {"k": "v"}) == {"a": "x v y", "b": 3}
    with pytest.raises(ValueError):
        substitute({"a": "${k}"}, {})


def test_check_kinds_are_registered() -> None:
    assert set(checks.KINDS) >= {
        "frontmost_app",
        "window_title",
        "app_running",
        "finder_path",
        "calendar_shows_today",
        "notes_note",
        "browser_url",
        "browser_title",
        "browser_tab_count",
        "page_scrolled",
        "media_state",
    }
    assert ok().ok
