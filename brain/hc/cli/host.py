"""Which app hosts this hc (F030 Rev 2 item 5, F018, F043): the agent must never act on it.

Walks the parent-process chain with `/bin/ps -o ppid=,comm= -p <pid>` (absolute path, argument list, no
shell, empty environment, short timeout) from our parent up to launchd. Every `.app` folder in each
process's executable path (outer app and nested helpers alike, e.g. Cursor's "Cursor Helper (Plugin).app")
is mapped to its `CFBundleIdentifier` with `plistlib` from `Contents/Info.plist`. The plist's id is used,
whatever the app is called (Cursor can report as another bundle). No `.app` anywhere in the chain (ssh,
tmux, a launchd job, an unknown host) gives None, and `hc run` refuses with exit 8.
Known limit: `comm` is the process's own argv[0]-derived path, which a parent process can spoof; the
kernel's path (`proc_pidpath`) needs ctypes, which the guardrails allow only in providers/fs_acl.py
(noted on F036). `ui_language()`
reads the Mac's first preferred language for the gate (AppleLanguages in the global preferences plist,
~/Library/Preferences/.GlobalPreferences.plist; checked on this Mac: a list like ["en-IN"]).

Docs checked 2026-12-17: https://docs.python.org/3.14/library/subprocess.html#subprocess.run and
https://docs.python.org/3.14/library/plistlib.html (stdlib, no new dependency); ps(1) on macOS 27:
`-o ppid=,comm=` prints the parent pid and the executable path with no header.
"""

import os
import plistlib
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

PS = "/bin/ps"
PS_TIMEOUT_S = 2.0
MAX_DEPTH = 64
PLIST_MAX = 1024 * 1024
_BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")
_LANGUAGE = re.compile(r"[A-Za-z]{2,8}(?:[-_][A-Za-z0-9]{1,8}){0,4}")

PsReader = Callable[[int], tuple[int, str] | None]  # pid -> (ppid, executable path)
PlistReader = Callable[[Path], str | None]  # .app folder -> CFBundleIdentifier


def read_ps(pid: int) -> tuple[int, str] | None:
    try:
        done = subprocess.run([PS, "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=PS_TIMEOUT_S, env={}, stdin=subprocess.DEVNULL, shell=False,
                              check=False)  # fmt: skip
    except OSError, subprocess.SubprocessError:
        return None
    parts = done.stdout.strip().split(None, 1)
    if done.returncode != 0 or len(parts) != 2 or not parts[0].isdigit():
        return None
    return int(parts[0]), parts[1]


def read_bundle_id(app: Path) -> str | None:
    try:
        with (app / "Contents" / "Info.plist").open("rb") as handle:
            data = plistlib.loads(handle.read(PLIST_MAX + 1))
    except OSError, ValueError, plistlib.InvalidFileException:
        return None
    value = data.get("CFBundleIdentifier") if isinstance(data, dict) else None
    return value if isinstance(value, str) else None


def ui_language(prefs: Path | None = None) -> str | None:
    """The first of the Mac's preferred languages (`AppleLanguages` in the global preferences plist), for
    GateContext.ui_language. Anything unreadable is None, which the gate treats as non-English."""
    path = prefs or Path.home() / "Library/Preferences/.GlobalPreferences.plist"
    try:
        with path.open("rb") as handle:
            data = plistlib.loads(handle.read(PLIST_MAX + 1))
    except OSError, ValueError, plistlib.InvalidFileException:
        return None
    languages = data.get("AppleLanguages") if isinstance(data, dict) else None
    first = languages[0] if isinstance(languages, list) and languages else None
    return first if isinstance(first, str) and _LANGUAGE.fullmatch(first) else None


def app_folders(executable: str) -> list[Path]:
    """Every `.app` folder on the path, outermost first."""
    path = Path(executable)
    return [Path(*path.parts[: i + 1]) for i, part in enumerate(path.parts) if part.endswith(".app")]


def host_bundle_ids(
    start: int | None = None, *, ps: PsReader = read_ps, plist: PlistReader = read_bundle_id
) -> frozenset[str] | None:
    """Bundle ids of every app in our parent chain, or None when there is none (refuse the run)."""
    pid = os.getppid() if start is None else start
    found: set[str] = set()
    seen: set[int] = set()
    for _ in range(MAX_DEPTH):
        if pid <= 1 or pid in seen:
            break
        seen.add(pid)
        row = ps(pid)
        if row is None:
            break
        ppid, executable = row
        for folder in app_folders(executable):
            bundle = plist(folder)
            if bundle is not None and _BUNDLE.fullmatch(bundle):
                found.add(bundle)
        pid = ppid
    return frozenset(found) or None
