"""Which app hosts this hc (F030 Rev 2 item 5, F018, F043, F179 (a)): the agent must never act on it.

Walks the parent-process chain from our parent up to launchd using kernel facts only (core/proc_path.py,
ADR 0031): for each pid, its kinfo_proc (parent pid and start time), then the kernel's path of its running
image, then the kinfo_proc again; both reads must agree, or the pid changed under us. argv[0] / `ps comm`
is never read: any parent can rename itself (`exec -a`, setproctitle). Every `.app` folder in each kernel
path (outer app and nested helpers alike, e.g. Cursor's "Cursor Helper (Plugin).app") is mapped to its
`CFBundleIdentifier` with `plistlib` from `Contents/Info.plist`. The plist's id is used, whatever the app is
called (Cursor can report as another bundle).

Fail closed: any hop that can't be read exactly (path or kinfo_proc unreadable, the two reads differ, a loop,
more than 64 hops) makes the host unknown (`host_unreadable`), and so does a chain with no `.app` at all
(`host_none`: ssh, tmux, a launchd job). `hc run` refuses both with exit 8; `host_lookup` keeps the reason
apart for tests and diagnostics. The interpreter's own `.app` (e.g. `…/Python.framework/…/Python.app`,
`org.python.python`) is the first hop and lands in the self ids too: harmless (nobody targets Python.app),
documented so nobody "fixes" it.

Docs checked 2026-12-17: https://docs.python.org/3.14/library/plistlib.html (stdlib); macOS 27.2 SDK
<libproc.h> and <sys/sysctl.h> for the kernel reads (core/proc_path.py).
"""

import os
import plistlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from hc.core.proc_path import ProcInfo, bsd_info, kernel_path

MAX_DEPTH = 64
PLIST_MAX = 1024 * 1024
_BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")

ProcReader = Callable[[int], ProcInfo | None]  # pid -> kernel parent pid and start time
PathReader = Callable[[int], str | None]  # pid -> kernel path of the running image
PlistReader = Callable[[Path], str | None]  # .app folder -> CFBundleIdentifier
Reason = Literal["ok", "host_none", "host_unreadable"]


@dataclass(frozen=True, slots=True)
class HostLookup:
    bundles: frozenset[str] | None
    reason: Reason


def read_bundle_id(app: Path) -> str | None:
    try:
        with (app / "Contents" / "Info.plist").open("rb") as handle:
            data = plistlib.loads(handle.read(PLIST_MAX + 1))
    except OSError, ValueError, plistlib.InvalidFileException:
        return None
    value = data.get("CFBundleIdentifier") if isinstance(data, dict) else None
    return value if isinstance(value, str) else None


def app_folders(executable: str) -> list[Path]:
    """Every `.app` folder on the path, outermost first."""
    path = Path(executable)
    return [Path(*path.parts[: i + 1]) for i, part in enumerate(path.parts) if part.endswith(".app")]


def host_lookup(
    start: int | None = None, *, proc: ProcReader = bsd_info, path: PathReader = kernel_path,
    plist: PlistReader = read_bundle_id,
) -> HostLookup:  # fmt: skip
    """Bundle ids of every app in our parent chain, with why there are none."""
    pid = os.getppid() if start is None else start
    unreadable = HostLookup(None, "host_unreadable")
    found: set[str] = set()
    seen: set[int] = set()
    for _ in range(MAX_DEPTH):
        if pid == 1:
            return HostLookup(frozenset(found), "ok") if found else HostLookup(None, "host_none")
        if pid <= 0 or pid in seen:
            return unreadable
        seen.add(pid)
        before = proc(pid)
        executable = path(pid)
        after = proc(pid)
        if before is None or executable is None or after != before:
            return unreadable
        for folder in app_folders(executable):
            bundle = plist(folder)
            if bundle is not None and _BUNDLE.fullmatch(bundle):
                found.add(bundle)
        pid = before.ppid
    return unreadable


def host_bundle_ids(
    start: int | None = None, *, proc: ProcReader = bsd_info, path: PathReader = kernel_path,
    plist: PlistReader = read_bundle_id,
) -> frozenset[str] | None:  # fmt: skip
    """Bundle ids of every app in our parent chain, or None when unknown (refuse the run)."""
    return host_lookup(start, proc=proc, path=path, plist=plist).bundles
