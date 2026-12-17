"""F030 Rev 2 item 5: the host app comes from the parent-process chain and each `.app`'s Info.plist."""

import plistlib
from pathlib import Path

import pytest

from hc.cli import host

CURSOR = "/Applications/Cursor.app/Contents/MacOS/Cursor"
HELPER = ("/Applications/Cursor.app/Contents/Frameworks/Cursor Helper (Plugin).app/Contents/MacOS/"
          "Cursor Helper (Plugin)")  # fmt: skip
PLISTS = {
    "/Applications/Cursor.app": "ai.x.grokbuild",  # Cursor reports as Grok Build: the plist's id wins
    "/Applications/Cursor.app/Contents/Frameworks/Cursor Helper (Plugin).app": "com.todesktop.helper.plugin",
    "/System/Applications/Utilities/Terminal.app": "com.apple.Terminal",
}


def ps_chain(chain: dict[int, tuple[int, str]]) -> host.PsReader:
    return lambda pid: chain.get(pid)


def plist(path: Path) -> str | None:
    return PLISTS.get(str(path))


def test_cursor_chain_gives_the_grok_build_bundle_and_its_helper() -> None:
    chain = {500: (400, "/bin/zsh"), 400: (300, HELPER), 300: (1, CURSOR)}
    got = host.host_bundle_ids(500, ps=ps_chain(chain), plist=plist)
    assert got == frozenset({"ai.x.grokbuild", "com.todesktop.helper.plugin"})


def test_terminal_chain() -> None:
    chain = {9: (8, "-zsh"), 8: (7, "/usr/bin/login"),
             7: (1, "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal")}  # fmt: skip
    assert host.host_bundle_ids(9, ps=ps_chain(chain), plist=plist) == frozenset({"com.apple.Terminal"})


@pytest.mark.parametrize("chain", [
    {9: (8, "/bin/zsh"), 8: (7, "/opt/homebrew/bin/tmux"), 7: (1, "/sbin/launchd")},  # tmux server
    {9: (8, "-zsh"), 8: (1, "/usr/sbin/sshd")},  # ssh
    {},  # ps failed
])  # fmt: skip
def test_no_app_in_the_chain_is_none(chain: dict[int, tuple[int, str]]) -> None:
    assert host.host_bundle_ids(9, ps=ps_chain(chain), plist=plist) is None


def test_loops_and_bad_ids_are_ignored() -> None:
    chain = {9: (8, CURSOR), 8: (9, CURSOR)}
    assert host.host_bundle_ids(9, ps=ps_chain(chain), plist=lambda _: "bad id with spaces") is None


def test_app_folders_lists_outer_and_nested() -> None:
    assert [str(p) for p in host.app_folders(HELPER)] == [
        "/Applications/Cursor.app",
        "/Applications/Cursor.app/Contents/Frameworks/Cursor Helper (Plugin).app",
    ]


def test_read_bundle_id_from_a_real_plist_file(tmp_path: Path) -> None:
    app = tmp_path / "Fake.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.fake"}))
    assert host.read_bundle_id(app) == "com.example.fake"
    assert host.read_bundle_id(tmp_path / "Missing.app") is None


def test_read_ps_runs_bin_ps_with_an_argument_list(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[object, dict[str, object]]] = []

    class Done:
        returncode, stdout = 0, "  412 /Applications/Cursor.app/Contents/MacOS/Cursor\n"

    def run(args: object, **kw: object) -> Done:
        seen.append((args, kw))
        return Done()

    monkeypatch.setattr(host.subprocess, "run", run)
    assert host.read_ps(77) == (412, CURSOR)
    ((args, kw),) = seen
    assert args == ["/bin/ps", "-o", "ppid=,comm=", "-p", "77"]
    assert kw["shell"] is False and kw["env"] == {} and kw["timeout"] == host.PS_TIMEOUT_S


@pytest.mark.parametrize(("value", "want"), [(["en-IN", "fr"], "en-IN"), ([], None), ("en", None),
                                             (["x y"], None)])  # fmt: skip
def test_ui_language_reads_the_first_preferred_language(tmp_path: Path, value: object,
                                                        want: str | None) -> None:  # fmt: skip
    prefs = tmp_path / "global.plist"
    prefs.write_bytes(plistlib.dumps({"AppleLanguages": value}))
    assert host.ui_language(prefs) == want
    assert host.ui_language(tmp_path / "missing.plist") is None
