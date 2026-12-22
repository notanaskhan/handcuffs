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
apart for tests and diagnostics. Each parent must have started no later than its child (a reused parent pid
is not the real parent): otherwise `host_unreadable`.
Interpreter apps (security review MEDIUM 1): `org.python.python` and the bundle of the interpreter running
hc (`kernel_path(os.getpid())`, e.g. `…/Python.framework/…/Python.app`) stay in the self ids when found, but
never make a chain `ok` alone: hc started from ipython or Jupyter inside tmux has only Python.app in its
chain, and that says nothing about the terminal the user types into (`host_none`, exit 8).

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
PYTHON_BUNDLE = "org.python.python"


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


def interpreter_bundles(
    *, path: PathReader = kernel_path, plist: PlistReader = read_bundle_id
) -> frozenset[str]:
    """`org.python.python` plus the app bundle whose own executable is the interpreter running hc (kernel
    path, `X.app/Contents/MacOS/<exe>`, e.g. Python.app). F159: an app that merely carries an interpreter
    elsewhere (handcuffs.app's bundled `Contents/Resources/brain/python/bin/python3.14`) is not an interpreter
    app: it is the menu-bar app that hosts this brain and must count as a host (and a self id)."""
    own = path(os.getpid())
    found = {PYTHON_BUNDLE}
    for folder in app_folders(own) if own is not None else []:
        if own is None or Path(own).parent != folder / "Contents" / "MacOS":
            continue
        bundle = plist(folder)
        if bundle is not None and _BUNDLE.fullmatch(bundle):
            found.add(bundle)
    return frozenset(found)


def host_lookup(
    start: int | None = None, *, proc: ProcReader = bsd_info, path: PathReader = kernel_path,
    plist: PlistReader = read_bundle_id, interpreters: frozenset[str] | None = None,
) -> HostLookup:  # fmt: skip
    """Bundle ids of every app in our parent chain, with why there are none. Interpreter bundles never make
    a chain `ok` on their own."""
    pid = os.getppid() if start is None else start
    skip = interpreter_bundles(path=path, plist=plist) if interpreters is None else interpreters
    unreadable = HostLookup(None, "host_unreadable")
    found: set[str] = set()
    seen: set[int] = set()
    child: ProcInfo | None = None
    for _ in range(MAX_DEPTH):
        if pid == 1:
            return HostLookup(frozenset(found), "ok") if found - skip else HostLookup(None, "host_none")
        if pid <= 0 or pid in seen:
            return unreadable
        seen.add(pid)
        before = proc(pid)
        executable = path(pid)
        after = proc(pid)
        if before is None or executable is None or after != before:
            return unreadable
        if child is not None and (before.start_sec, before.start_usec) > (child.start_sec, child.start_usec):
            return unreadable  # started after its child: a reused pid, not the real parent
        child = before
        for folder in app_folders(executable):
            bundle = plist(folder)
            if bundle is not None and _BUNDLE.fullmatch(bundle):
                found.add(bundle)
        pid = before.ppid
    return unreadable


def host_bundle_ids(
    start: int | None = None, *, proc: ProcReader = bsd_info, path: PathReader = kernel_path,
    plist: PlistReader = read_bundle_id, interpreters: frozenset[str] | None = None,
) -> frozenset[str] | None:  # fmt: skip
    """Bundle ids of every app in our parent chain, or None when unknown (refuse the run)."""
    return host_lookup(start, proc=proc, path=path, plist=plist, interpreters=interpreters).bundles
