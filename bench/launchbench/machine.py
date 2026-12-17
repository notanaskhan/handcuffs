"""F139: machine, versions, load and commit for the report. No subprocess: sysctlbyname through ctypes, and
the commit read from the .git files. Anything that fails reads "unknown", never an error. The only bench
module allowed to import ctypes (tests/guardrails/test_bench_offline.py).
"""

import ctypes
import ctypes.util
import os
import platform
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

import hc

UNKNOWN = "unknown"
_HEX = frozenset("0123456789abcdef")


def sysctl_string(name: str) -> str:
    """`sysctlbyname(name)` as text (macOS)."""
    path = ctypes.util.find_library("c")
    if path is None:
        raise OSError("libc not found")
    libc = ctypes.CDLL(path, use_errno=True)
    size = ctypes.c_size_t(0)
    if libc.sysctlbyname(name.encode(), None, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
        raise OSError(ctypes.get_errno(), "sysctlbyname size")
    buf = ctypes.create_string_buffer(size.value)
    if libc.sysctlbyname(name.encode(), buf, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
        raise OSError(ctypes.get_errno(), "sysctlbyname value")
    return buf.value.decode("utf-8", "replace").strip() or UNKNOWN


def _safe(read: Callable[[], str]) -> str:
    try:
        value = read()
    except Exception:
        return UNKNOWN
    return value if isinstance(value, str) and value else UNKNOWN


def machine(sysctl: Callable[[str], str] = sysctl_string) -> dict[str, Any]:
    return {"model": _safe(lambda: sysctl("hw.model")),
            "chip": _safe(lambda: sysctl("machdep.cpu.brand_string")),
            "cores": os.cpu_count() or 0, "macos": _safe(lambda: platform.mac_ver()[0]),
            "arch": _safe(platform.machine)}  # fmt: skip


def versions() -> dict[str, str]:
    return {"python": platform.python_version(), "httpx": httpx.__version__, "hc": hc.__version__}


def _git_dir(root: Path) -> Path:
    dot = root / ".git"
    if dot.is_file():  # a worktree: "gitdir: <path>"
        text = dot.read_text(encoding="utf-8").strip()
        if not text.startswith("gitdir:"):
            raise ValueError("not a gitdir file")
        found = Path(text.removeprefix("gitdir:").strip())
        return found if found.is_absolute() else (root / found)
    return dot


def _sha(text: str) -> str:
    value = text.strip()
    if len(value) != 40 or not set(value) <= _HEX:
        raise ValueError("not a commit id")
    return value


def git_commit(root: Path) -> str:
    """HEAD's commit id from the .git files (worktree gitdir, commondir, loose ref, packed-refs)."""

    def read() -> str:
        gitdir = _git_dir(root)
        head = (gitdir / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return _sha(head)
        ref = head.removeprefix("ref:").strip()
        common = gitdir
        if (gitdir / "commondir").is_file():
            common = (gitdir / (gitdir / "commondir").read_text(encoding="utf-8").strip()).resolve()
        for base in (gitdir, common):
            if (base / ref).is_file():
                return _sha((base / ref).read_text(encoding="utf-8"))
        for line in (common / "packed-refs").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == ref:
                return _sha(parts[0])
        raise ValueError("ref not found")

    return _safe(read)


def load(getloadavg: Callable[[], tuple[float, float, float]] = os.getloadavg) -> float:
    try:
        return float(getloadavg()[0])
    except OSError:
        return 0.0
