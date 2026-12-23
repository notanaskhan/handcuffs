"""Live harness: setup steps build the right scripts and fail closed, on a FakeEnv (nothing runs)."""

import pytest

from unit.live.support import FakeEnv, fail

from hclive import osa, setup_steps  # isort: skip
from hclive.setup_steps import run_step  # isort: skip


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup_steps, "_sleep", [lambda _s: None])


def test_quote_escapes_and_refuses_newlines() -> None:
    assert osa.quote('a "b" \\c') == '"a \\"b\\" \\\\c"'
    with pytest.raises(ValueError):
        osa.quote("a\nb")


def test_quit_app_waits_until_gone() -> None:
    answers = iter(["", "true", "true", "false"])
    env = FakeEnv(lambda argv, stdin: next(answers))
    assert run_step(env, "quit_app", {"bundle_id": "com.apple.calculator"}, {}).ok
    assert 'application id "com.apple.calculator"' in env.scripts()[0]
    stuck = FakeEnv(lambda argv, stdin: "true")
    done = run_step(stuck, "quit_app", {"bundle_id": "com.x"}, {})
    assert not done.ok and "still running" in done.detail


def test_browser_reset_chrome_and_safari() -> None:
    env = FakeEnv()
    assert run_step(env, "browser_reset", {"urls": ["https://a.example/", "https://b.example/"]}, {}).ok
    script = env.scripts()[0]
    assert 'tell application "Google Chrome"' in script and "close every window" in script
    assert 'set URL of active tab of w to "https://a.example/"' in script
    assert 'make new tab with properties {URL:"https://b.example/"}' in script
    env = FakeEnv()
    assert run_step(env, "browser_reset", {"browser": "safari", "urls": ["https://a.example/"]}, {}).ok
    assert 'tell application "Safari"' in env.scripts()[0]


@pytest.mark.parametrize(
    "params",
    [
        {"urls": []},
        {"urls": ["file:///etc/passwd"]},
        {"urls": "https://x/"},
        {"urls": ["https://x/"], "browser": "edge"},
    ],
)
def test_browser_reset_rejects_bad_params(params: dict[str, object]) -> None:
    env = FakeEnv()
    done = run_step(env, "browser_reset", params, {})
    assert not done.ok and env.calls == []


def test_browser_js_capture() -> None:
    captured: dict[str, str] = {}
    env = FakeEnv(lambda argv, stdin: "https://python.org/about/")
    assert run_step(env, "browser_js", {"js": "1", "capture": "second"}, captured).ok
    assert captured == {"second": "https://python.org/about/"}
    assert "execute active tab of front window javascript" in env.scripts()[0]
    empty = run_step(FakeEnv(lambda a, s: ""), "browser_js", {"js": "1", "capture": "k"}, captured)
    assert not empty.ok and "returned nothing" in empty.detail


def test_wait_for_js() -> None:
    answers = iter(["loading", "loading", "complete"])
    assert run_step(
        FakeEnv(lambda a, s: next(answers)),
        "wait_for_js",
        {"js": "document.readyState", "equals": "complete"},
        {},
    ).ok
    done = run_step(
        FakeEnv(lambda a, s: "loading"), "wait_for_js", {"js": "x", "equals": "y", "timeout_s": 1}, {}
    )
    assert not done.ok and "never returned" in done.detail


def test_failures_carry_the_reason() -> None:
    done = run_step(
        FakeEnv(lambda a, s: fail("Not authorized to send Apple events")),
        "activate_app",
        {"bundle_id": "com.x"},
        {},
    )
    assert not done.ok and "Not authorized" in done.detail
    assert not run_step(FakeEnv(), "media_pause", {"app": "winamp"}, {}).ok
    assert not run_step(FakeEnv(), "calendar_view", {"offset_days": "200"}, {}).ok


def test_simple_steps() -> None:
    env = FakeEnv()
    assert run_step(env, "open_url", {"url": "https://example.com/"}, {}).ok
    assert env.calls[-1][0] == ["/usr/bin/open", "-b", "com.google.Chrome", "https://example.com/"]
    assert run_step(env, "launch_app", {"bundle_id": "com.apple.Notes"}, {}).ok
    assert env.calls[-1][0] == ["/usr/bin/open", "-b", "com.apple.Notes"]
    assert run_step(env, "finder_reset", {"path": "/Applications"}, {}).ok
    assert 'POSIX file "/Applications"' in env.scripts()[-1]
    assert run_step(env, "calendar_view", {"offset_days": 200}, {}).ok
    assert "(200 * days)" in env.scripts()[-1]
    assert run_step(env, "notes_delete_titled", {"title": "hc test"}, {}).ok
    assert 'every note whose name is "hc test"' in env.scripts()[-1]
    assert run_step(env, "media_pause", {"app": "spotify"}, {}).ok
    assert run_step(env, "sleep", {"seconds": 0}, {}).ok
    assert run_step(env, "applescript", {"source": "return 1"}, {}).ok
