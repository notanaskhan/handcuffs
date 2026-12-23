"""Kernel facts about a process that its argv can't change (F179 (a), ADR 0031).

`hc run` must never act on the app hosting it, so it walks its parent chain. `ps -o comm=` reports argv[0],
which any parent can set (`exec -a`, setproctitle; Cursor's pty helper already reads "Cursor Helper:
terminal pty-host"). These two reads come from the kernel instead:

- `kernel_path(pid)`: `proc_pidpath(pid, buf, PROC_PIDPATHINFO_MAXSIZE)` from /usr/lib/libproc.dylib
  (macOS 27.2 SDK <libproc.h>; PROC_PIDPATHINFO_MAXSIZE = 4 * MAXPATHLEN = 4096). It returns the byte length
  of the running image's path, or <= 0 with errno. Readable for root-owned processes too (pid 1 checked).
- `bsd_info(pid)`: `sysctl({CTL_KERN, KERN_PROC, KERN_PROC_PID, pid})` fills a `struct kinfo_proc` (macOS 27.2
  SDK <sys/sysctl.h>, the source `ps` itself reads; works for root-owned `login` and `sshd`, where
  proc_pidinfo(PROC_PIDTBSDINFO) fails with EPERM). sizeof == 648. Only two fields are read, by offset:
  `kp_proc.p_starttime` (struct timeval at 0: int64 tv_sec, int32 tv_usec) and `kp_eproc.e_ppid` (int32 at
  560). The command and login name fields are deliberately not modelled (they are argv-derived or
  user-set). A missing pid gives rc 0 with length 0: None.

- `hypervisor_present()` (live harness, docs/live/README.md): `sysctlbyname("kern.hv_vmm_present")`, an int
  the kernel sets to 1 when macOS runs as a guest of a hypervisor (Apple's Virtualization framework included;
  0 on a bare-metal Mac). Software in the guest can't set it. Read only to decide that `hc run
  --harness-confirm` runs in a harness VM (hc.cli.harness_vm).

Anything unexpected (a failed call, a short read, a relative or undecodable path) is None, and the caller
refuses. Stdlib `ctypes` (https://docs.python.org/3.14/library/ctypes.html) is allowed here and in
core/fs_acl.py only (tests/guardrails/imports.py `CTYPES_ALLOWED`).
"""

import ctypes
import os
from dataclasses import dataclass
from typing import Any

__all__ = ["KINFO_PROC_SIZE", "ProcInfo", "bsd_info", "hypervisor_present", "kernel_path"]

PATH_MAX_SIZE = 4096  # PROC_PIDPATHINFO_MAXSIZE
CTL_KERN, KERN_PROC, KERN_PROC_PID = 1, 14, 1
KINFO_PROC_SIZE = 648
STARTTIME_OFFSET = 0
PPID_OFFSET = 560
_LIBPROC = "/usr/lib/libproc.dylib"
_LIBC = "/usr/lib/libSystem.B.dylib"


class KinfoProc(ctypes.Structure):
    """`struct kinfo_proc` as an opaque 648-byte block with the two fields F179 reads."""

    _fields_ = (
        ("start_sec", ctypes.c_int64),  # kp_proc.p_starttime.tv_sec (p_un union, offset 0)
        ("start_usec", ctypes.c_int32),  # kp_proc.p_starttime.tv_usec
        ("_opaque_a", ctypes.c_char * (PPID_OFFSET - 12)),
        ("e_ppid", ctypes.c_int32),  # kp_eproc.e_ppid
        ("_opaque_b", ctypes.c_char * (KINFO_PROC_SIZE - PPID_OFFSET - 4)),
    )


@dataclass(frozen=True, slots=True)
class ProcInfo:
    ppid: int
    start_sec: int
    start_usec: int


_libs: dict[str, Any] = {}


def _lib(path: str) -> Any:
    if path not in _libs:
        lib = ctypes.CDLL(path, use_errno=True)
        if path == _LIBPROC:
            lib.proc_pidpath.restype = ctypes.c_int
            lib.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        else:
            lib.sysctl.restype = ctypes.c_int
            size_p = ctypes.POINTER(ctypes.c_size_t)
            lib.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p, size_p,
                                   ctypes.c_void_p, ctypes.c_size_t]  # fmt: skip
            lib.sysctlbyname.restype = ctypes.c_int
            lib.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, size_p, ctypes.c_void_p,
                                         ctypes.c_size_t]  # fmt: skip
        _libs[path] = lib
    return _libs[path]


def kernel_path(pid: int) -> str | None:
    """The absolute path of the process's running image, from the kernel; None when it can't be read."""
    if type(pid) is not int or pid <= 0:
        return None
    try:
        lib = _lib(_LIBPROC)
    except OSError:
        return None
    buffer = ctypes.create_string_buffer(PATH_MAX_SIZE)
    length = lib.proc_pidpath(pid, buffer, PATH_MAX_SIZE)
    if type(length) is not int or length <= 0 or length >= PATH_MAX_SIZE:
        return None
    raw = buffer.raw[:length]
    if b"\x00" in raw:
        return None
    try:
        path = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return path if os.path.isabs(path) else None


def bsd_info(pid: int) -> ProcInfo | None:
    """The kernel's parent pid and start time of `pid`; None when it can't be read exactly."""
    if type(pid) is not int or pid <= 0:
        return None
    try:
        lib = _lib(_LIBC)
    except OSError:
        return None
    mib = (ctypes.c_int * 4)(CTL_KERN, KERN_PROC, KERN_PROC_PID, pid)
    info = KinfoProc()
    size = ctypes.c_size_t(ctypes.sizeof(info))
    rc = lib.sysctl(mib, 4, ctypes.byref(info), ctypes.byref(size), None, 0)
    if rc != 0 or size.value != KINFO_PROC_SIZE:  # a missing pid: rc 0 with length 0
        return None
    if info.start_sec <= 0 or info.e_ppid < 0:
        return None
    return ProcInfo(ppid=int(info.e_ppid), start_sec=int(info.start_sec), start_usec=int(info.start_usec))


def hypervisor_present() -> bool | None:
    """True when the kernel says this macOS is a hypervisor's guest (`kern.hv_vmm_present` == 1), False when
    it says 0, None when it can't be read exactly (the caller refuses)."""
    try:
        lib = _lib(_LIBC)
    except OSError:
        return None
    value = ctypes.c_int32(-1)
    size = ctypes.c_size_t(ctypes.sizeof(value))
    rc = lib.sysctlbyname(b"kern.hv_vmm_present", ctypes.byref(value), ctypes.byref(size), None, 0)
    if rc != 0 or size.value != ctypes.sizeof(value) or value.value not in (0, 1):
        return None
    return value.value == 1
