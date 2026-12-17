"""F179 (a): kernel_path (proc_pidpath) and bsd_info (sysctl kinfo_proc); fakes for every failure shape."""

import ctypes
import os
from typing import Any

import pytest

from hc.core import proc_path
from hc.core.proc_path import KINFO_PROC_SIZE, KinfoProc


def test_kinfo_proc_layout() -> None:
    assert ctypes.sizeof(KinfoProc) == KINFO_PROC_SIZE == 648
    assert KinfoProc.start_sec.offset == 0
    assert KinfoProc.start_usec.offset == 8
    assert KinfoProc.e_ppid.offset == 560
    names = {field[0] for field in KinfoProc._fields_}
    assert not names & {"p_comm", "e_login", "e_wmesg", "comm", "name"}


def test_real_bsd_info_for_launchd_and_ourselves() -> None:
    launchd = proc_path.bsd_info(1)
    assert launchd is not None and launchd.ppid == 0 and launchd.start_sec > 0
    me = proc_path.bsd_info(os.getpid())
    assert me is not None and me.ppid == os.getppid()


def test_real_kernel_path_for_ourselves_and_launchd() -> None:
    mine = proc_path.kernel_path(os.getpid())
    assert mine is not None and os.path.isabs(mine)
    assert proc_path.kernel_path(1) == "/sbin/launchd"


@pytest.mark.parametrize("pid", [0, -1, 2**31 - 1])
def test_bad_or_missing_pids_are_none(pid: int) -> None:
    assert proc_path.bsd_info(pid) is None
    assert proc_path.kernel_path(pid) is None


class FakeSysctl:
    def __init__(self, rc: int, length: int, start: int = 100, ppid: int = 7) -> None:
        self.rc, self.length, self.start, self.ppid = rc, length, start, ppid

    def sysctl(self, mib: Any, n: int, out: Any, size: Any, new: Any, newlen: int) -> int:
        info = ctypes.cast(out, ctypes.POINTER(KinfoProc)).contents
        info.start_sec, info.e_ppid = self.start, self.ppid
        ctypes.cast(size, ctypes.POINTER(ctypes.c_size_t)).contents.value = self.length
        return self.rc


@pytest.mark.parametrize(("rc", "length", "start"), [(0, 0, 100), (-1, 648, 100), (0, 647, 100), (0, 648, 0)])
def test_sysctl_failures_are_none(monkeypatch: pytest.MonkeyPatch, rc: int, length: int, start: int) -> None:
    monkeypatch.setattr(proc_path, "_lib", lambda _: FakeSysctl(rc, length, start))
    assert proc_path.bsd_info(42) is None


def test_sysctl_success_reads_the_two_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proc_path, "_lib", lambda _: FakeSysctl(0, 648, start=1234, ppid=99))
    got = proc_path.bsd_info(42)
    assert got is not None and (got.ppid, got.start_sec) == (99, 1234)


class FakePidpath:
    def __init__(self, data: bytes, ret: int | None = None) -> None:
        self.data, self.ret = data, ret

    def proc_pidpath(self, pid: int, buffer: Any, size: int) -> int:
        ctypes.memmove(buffer, self.data, min(len(self.data), size))
        return len(self.data) if self.ret is None else self.ret


@pytest.mark.parametrize(("data", "ret"), [
    (b"relative/bin/tool", None), (b"/Applications/\xff.app/x", None), (b"/bin/zsh", 0), (b"/bin/zsh", -1),
    (b"/bin/zsh", 4096), (b"/bin/z\x00sh", None),
])  # fmt: skip
def test_bad_paths_are_none(monkeypatch: pytest.MonkeyPatch, data: bytes, ret: int | None) -> None:
    monkeypatch.setattr(proc_path, "_lib", lambda _: FakePidpath(data, ret))
    assert proc_path.kernel_path(42) is None


def test_a_good_path_is_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proc_path, "_lib", lambda _: FakePidpath(b"/usr/bin/login"))
    assert proc_path.kernel_path(42) == "/usr/bin/login"


def test_library_load_failure_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_: str) -> Any:
        raise OSError("no library")

    monkeypatch.setattr(proc_path, "_lib", broken)
    assert proc_path.kernel_path(42) is None and proc_path.bsd_info(42) is None
