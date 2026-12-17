"""F179 (a): the host app comes from kernel facts (path + kinfo_proc per hop), never from argv[0]/comm."""

import inspect
import plistlib
from pathlib import Path

import pytest

from hc.cli import host
from hc.core.proc_path import ProcInfo

CURSOR = "/Applications/Cursor.app/Contents/MacOS/Cursor"
HELPER = ("/Applications/Cursor.app/Contents/Frameworks/Cursor Helper (Plugin).app/Contents/MacOS/"
          "Cursor Helper (Plugin)")  # fmt: skip
TERMINAL = "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"
PLISTS = {
    "/Applications/Cursor.app": "ai.x.grokbuild",  # Cursor reports as Grok Build: the plist's id wins
    "/Applications/Cursor.app/Contents/Frameworks/Cursor Helper (Plugin).app": "com.todesktop.helper.plugin",
    "/System/Applications/Utilities/Terminal.app": "com.apple.Terminal",
    "/Applications/Other.app": "com.example.other",
}
Rows = dict[int, tuple[int, str | None]]


def plist(path: Path) -> str | None:
    return PLISTS.get(str(path))


class Chain:
    """pid -> (ppid, kernel path). `comm` is what argv[0] would claim: kept only to show nothing reads it."""

    def __init__(self, rows: Rows, comm: dict[int, str] | None = None) -> None:
        self.rows = rows
        self.comm = comm or {}
        self.proc_calls: list[int] = []

    def proc(self, pid: int) -> ProcInfo | None:
        """Rows are listed child first, so a parent started earlier: start = 10000 - its position."""
        self.proc_calls.append(pid)
        row = self.rows.get(pid)
        order = list(self.rows).index(pid) if row is not None else 0
        return None if row is None else ProcInfo(ppid=row[0], start_sec=10000 - order, start_usec=0)

    def path(self, pid: int) -> str | None:
        row = self.rows.get(pid)
        return None if row is None else row[1]

    def lookup(self, start: int) -> host.HostLookup:
        return host.host_lookup(start, proc=self.proc, path=self.path, plist=plist, interpreters=INTERPRETERS)


PYTHON_APP = (
    "/opt/homebrew/Frameworks/Python.framework/Versions/3.14/Resources/Python.app/Contents/MacOS/Python"
)
PLISTS["/opt/homebrew/Frameworks/Python.framework/Versions/3.14/Resources/Python.app"] = "org.python.python"
INTERPRETERS = frozenset({"org.python.python"})


def test_an_interpreter_app_alone_is_no_host() -> None:
    """Security review MEDIUM 1: hc under ipython/Jupyter in tmux (chain: Python.app, python, hc)."""
    chain = Chain({9: (8, "/bin/zsh"), 8: (7, PYTHON_APP), 7: (1, "/opt/homebrew/bin/tmux")})
    assert chain.lookup(9) == host.HostLookup(None, "host_none")


def test_an_interpreter_app_under_terminal_stays_in_the_self_ids() -> None:
    chain = Chain({9: (8, PYTHON_APP), 8: (7, "/bin/zsh"), 7: (1, TERMINAL)})
    got = chain.lookup(9)
    assert got.reason == "ok" and got.bundles == frozenset({"org.python.python", "com.apple.Terminal"})


def test_the_running_interpreters_own_app_counts_as_an_interpreter() -> None:
    own = host.interpreter_bundles(path=lambda _: PYTHON_APP, plist=plist)
    assert own == frozenset({"org.python.python"})
    assert host.interpreter_bundles(path=lambda _: "/usr/bin/python3", plist=plist) == frozenset(
        {"org.python.python"}
    )


def test_a_parent_started_after_its_child_is_unreadable() -> None:
    """Security review LOW: a reused parent pid (started after the child) is not the real parent."""
    reads = {9: ProcInfo(8, 100, 0), 8: ProcInfo(1, 200, 0)}
    got = host.host_lookup(9, proc=lambda pid: reads.get(pid), path=lambda _: TERMINAL, plist=plist,
                           interpreters=INTERPRETERS)  # fmt: skip
    assert got == host.HostLookup(None, "host_unreadable")


def test_comm_says_zsh_but_the_kernel_path_is_terminal() -> None:
    chain = Chain({501: (500, "/bin/zsh"), 500: (1, TERMINAL)}, comm={500: "/usr/bin/zsh"})
    assert chain.lookup(501) == host.HostLookup(frozenset({"com.apple.Terminal"}), "ok")


def test_comm_names_an_app_but_the_kernel_path_is_a_plain_binary() -> None:
    chain = Chain({501: (500, "/bin/zsh"), 500: (1, "/usr/local/bin/tool")},
                  comm={500: "/Applications/Other.app/Contents/MacOS/Other"})  # fmt: skip
    assert chain.lookup(501) == host.HostLookup(None, "host_none")


def test_the_readers_have_no_comm_parameter() -> None:
    for fn in (host.host_lookup, host.host_bundle_ids):
        assert set(inspect.signature(fn).parameters) == {"start", "proc", "path", "plist", "interpreters"}


@pytest.mark.parametrize("rows", [
    {501: (500, "/bin/zsh"), 500: (400, None), 400: (1, TERMINAL)},  # the 2nd hop's path is unreadable
    {501: (500, "/bin/zsh")},  # the 2nd hop's kinfo_proc is unreadable (gone)
    {501: (500, "/bin/zsh"), 500: (501, TERMINAL)},  # a loop
])  # fmt: skip
def test_an_unreadable_hop_refuses_even_with_an_app_further_up(rows: Rows) -> None:
    assert Chain(rows).lookup(501) == host.HostLookup(None, "host_unreadable")
    assert host.host_bundle_ids(501, proc=Chain(rows).proc, path=Chain(rows).path, plist=plist) is None


def test_an_unreadable_hop_after_an_app_refuses() -> None:
    """I1 / mutant M2: an app found below an unreadable hop must not make the chain `ok`."""
    chain = Chain({501: (500, HELPER), 500: (400, None), 400: (1, TERMINAL)})
    assert chain.lookup(501) == host.HostLookup(None, "host_unreadable")


def test_depth_over_64_refuses() -> None:
    rows: Rows = {pid: (pid + 1, "/bin/zsh") for pid in range(10, 80)}
    rows[80] = (1, TERMINAL)
    assert Chain(rows).lookup(10).reason == "host_unreadable"


def test_the_kinfo_proc_is_read_before_and_after_the_path() -> None:
    chain = Chain({501: (1, TERMINAL)})
    chain.lookup(501)
    assert chain.proc_calls == [501, 501]


@pytest.mark.parametrize("second", [ProcInfo(1, 101, 0), ProcInfo(7, 100, 0), None])
def test_a_pid_that_changes_between_the_two_reads_refuses(second: ProcInfo | None) -> None:
    reads: list[ProcInfo | None] = [ProcInfo(1, 100, 0), second]
    got = host.host_lookup(501, proc=lambda _: reads.pop(0), path=lambda _: TERMINAL, plist=plist)
    assert got == host.HostLookup(None, "host_unreadable")


def test_cursor_chain_gives_the_grok_build_bundle_and_its_helper() -> None:
    chain = Chain({500: (400, "/bin/zsh"), 400: (300, HELPER), 300: (1, CURSOR)},
                  comm={400: "Cursor Helper: terminal pty-host"})  # fmt: skip
    assert chain.lookup(500).bundles == frozenset({"ai.x.grokbuild", "com.todesktop.helper.plugin"})


def test_terminal_through_root_login() -> None:
    chain = Chain({9: (8, "/bin/zsh"), 8: (7, "/usr/bin/login"), 7: (1, TERMINAL)})
    got = host.host_bundle_ids(9, proc=chain.proc, path=chain.path, plist=plist)
    assert got == frozenset({"com.apple.Terminal"})


@pytest.mark.parametrize("rows", [
    {9: (8, "/bin/zsh"), 8: (7, "/opt/homebrew/bin/tmux"), 7: (1, "/sbin/launchd")},  # tmux server
    {9: (8, "/bin/zsh"), 8: (1, "/usr/sbin/sshd")},  # ssh
])  # fmt: skip
def test_no_app_in_the_chain_is_host_none(rows: Rows) -> None:
    assert Chain(rows).lookup(9) == host.HostLookup(None, "host_none")


def test_bad_plist_ids_are_ignored() -> None:
    chain = Chain({9: (1, CURSOR)})
    got = host.host_lookup(9, proc=chain.proc, path=chain.path, plist=lambda _: "bad id with spaces")
    assert got == host.HostLookup(None, "host_none")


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


def test_the_real_chain_of_this_test_process_is_readable() -> None:
    """Offline, own process tree only: every hop up to launchd is readable from the kernel."""
    assert host.host_lookup().reason in ("ok", "host_none")
