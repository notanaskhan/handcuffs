"""F165 process preflight and runner (docs/sprints/F165.md §3.4, §3.6): reads `ps` only, refuses while a
Chrome that isn't ours, the demo Chrome, TextEdit or FixtureApp runs; runs nothing but open and ps."""

import subprocess
from pathlib import Path

import pytest

from hc.cli.demo import apps
from hc.cli.demo.layout import OK, PREFLIGHT, Refused
from unit.demo.kit import CHROME_APP, Env, FakeRunner, make_env, snapshot

SPACED = "/Users/x/Library/Application Support/handcuffs/handcuffs-demo"


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return make_env(tmp_path)


def _ps(*args: str) -> str:
    return "".join(f"  {100 + i} {a}\n" for i, a in enumerate(args))


def _ours(root: str) -> str:
    return f"{CHROME_APP} --user-data-dir={root}/chrome-profile --disk-cache-dir={root}/chrome-profile/Cache"


def _reset_refused(env: Env, ps: str, capsys: pytest.CaptureFixture[str]) -> str:
    before = snapshot(env.base)
    assert env.reset(runner=FakeRunner(ps=ps)) == PREFLIGHT
    assert snapshot(env.base) == before and env.runner.opens == [] and env.prompts == []
    return capsys.readouterr().err


@pytest.mark.parametrize(
    "exe", [CHROME_APP, "/Users/x/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
)
def test_users_chrome_anywhere_refuses(env: Env, exe: str, capsys: pytest.CaptureFixture[str]) -> None:
    err = _reset_refused(env, _ps(f"{exe} --profile-directory=Secret"), capsys)
    assert "quit your own Chrome" in err and "Secret" not in err


def test_demo_chrome_refuses(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    assert "demo Chrome" in _reset_refused(env, _ps(_ours(str(env.root))), capsys)


@pytest.mark.parametrize(
    "line,ours",
    [
        (_ours(SPACED), True),
        (f"{CHROME_APP} --user-data-dir={SPACED}/chrome-profile", True),
        (f"{CHROME_APP} --user-data-dir={SPACED}/chrome-profile2", False),
        (f"{CHROME_APP} --user-data-dir={SPACED}/chrome-profile/../x", False),
        (f"{CHROME_APP} --user-data-dir {SPACED}/chrome-profile", False),
        (f"{CHROME_APP} --x--user-data-dir={SPACED}/chrome-profile", False),
        (CHROME_APP, False),
    ],
)
def test_our_flag_is_an_exact_token(line: str, ours: bool) -> None:
    assert apps.is_ours(line, SPACED) is ours


def test_helpers_alone_do_not_count(env: Env) -> None:
    helper = (
        "/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Versions/1/"
        "Helpers/Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper --type=renderer"
    )
    assert env.reset(runner=FakeRunner(ps=_ps(helper, "/usr/bin/vim notes"))) == OK


@pytest.mark.parametrize(
    "line",
    [
        "/System/Applications/TextEdit.app/Contents/MacOS/TextEdit",
        "/x/FixtureApp.app/Contents/MacOS/FixtureApp",
    ],
)
def test_textedit_or_fixture_running_refuses(env: Env, line: str, capsys: pytest.CaptureFixture[str]) -> None:
    _reset_refused(env, _ps(line), capsys)


def test_fixture_app_missing_refuses(env: Env, capsys: pytest.CaptureFixture[str]) -> None:
    (env.repo / "app" / ".build" / "FixtureApp.app").rmdir()
    assert "make fixture" in _reset_refused(env, "", capsys)


def test_ps_failure_refuses(env: Env) -> None:
    class Broken(FakeRunner):
        def __call__(self, argv: list[str]) -> tuple[int, str]:
            super().__call__(argv)
            return 1, ""

    assert env.reset(runner=Broken()) == PREFLIGHT
    assert not env.root.exists()


def test_clean_preflight(env: Env) -> None:
    assert env.reset() == OK
    assert env.clean(runner=FakeRunner(ps=_ps(f"{CHROME_APP} --profile-directory=Default"))) == OK
    assert env.reset() == OK
    textedit = "/System/Applications/TextEdit.app/Contents/MacOS/TextEdit"
    assert env.clean(runner=FakeRunner(ps=_ps(textedit))) == PREFLIGHT
    assert env.clean(runner=FakeRunner(ps=_ps(_ours(str(env.root))))) == PREFLIGHT
    assert env.root.exists()
    assert env.clean() == OK
    assert all(call[0] == apps.PS for call in env.runner.calls)


@pytest.mark.parametrize(
    "argv",
    [["/bin/sh", "-c", "x"], ["open", "-a", "x"], ["/usr/bin/osascript", "-e", "x"], [], ("/usr/bin/open",),
     "/usr/bin/open", [apps.OPEN, 1]],
)  # fmt: skip
def test_runner_refuses_before_spawning(argv: object, monkeypatch: pytest.MonkeyPatch) -> None:
    spawned: list[object] = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: spawned.append(a))
    with pytest.raises(ValueError):
        apps.run(argv)  # type: ignore[arg-type]
    assert spawned == []


def test_runner_never_uses_a_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, object]] = []

    def fake(argv: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        seen.append(kw)
        return subprocess.CompletedProcess(argv, 0, "out", "")

    monkeypatch.setattr(subprocess, "run", fake)
    assert apps.run([apps.PS, "-axww"]) == (0, "out")
    assert "shell" not in seen[0] and seen[0]["stdin"] is subprocess.DEVNULL


def test_refused_carries_code() -> None:
    assert Refused(PREFLIGHT, "x").code == PREFLIGHT


@pytest.mark.parametrize(
    "line",
    [
        "/Users/x/My -Apps/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Users/x/My -Apps/Google Chrome.app/Contents/MacOS/Google Chrome --flag",
        "Google Chrome.app/Contents/MacOS/Google Chrome",
    ],
)
def test_chrome_with_unusual_install_path_is_detected(
    env: Env, line: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "quit your own Chrome" in _reset_refused(env, _ps(line), capsys)
