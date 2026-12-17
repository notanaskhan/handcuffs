"""The only place `make demo` runs programs: `/usr/bin/open` and `/bin/ps` (F165 contract §1.2, §3.4).

`Runner` refuses any other program, a non-list argv and a shell before anything is spawned. The process
preflight only reads `ps` output; nothing here kills, quits or signals a process. Refusal messages never
contain another process's arguments.
"""

import subprocess
from collections.abc import Callable, Sequence

from hc.cli.demo.layout import CHROME, DOC, PREFLIGHT, Refused

OPEN = "/usr/bin/open"
PS = "/bin/ps"
PROGRAMS = frozenset({OPEN, PS})
PS_ARGV = [PS, "-axww", "-o", "pid=,args="]
CHROME_EXE = "Google Chrome.app/Contents/MacOS/Google Chrome"
TEXTEDIT_EXE = "TextEdit.app/Contents/MacOS/TextEdit"
FIXTURE_EXE = "FixtureApp.app/Contents/MacOS/FixtureApp"
CHROME_ID = "com.google.Chrome"
TEXTEDIT_ID = "com.apple.TextEdit"

type Run = Callable[[list[str]], tuple[int, str]]


def check_argv(argv: object) -> list[str]:
    if type(argv) is not list or not argv or not all(type(a) is str for a in argv):
        raise ValueError("demo runner: argv must be a non-empty list of strings")
    if argv[0] not in PROGRAMS:
        raise ValueError("demo runner: only /usr/bin/open and /bin/ps may run")
    return argv


def run(argv: list[str]) -> tuple[int, str]:
    """The real runner: exit status and stdout. No shell, no stdin, absolute program only."""
    checked = check_argv(argv)
    proc = subprocess.run(  # its own session: no controlling terminal (ADR 0046 addendum)
        checked, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=30,
        start_new_session=True,
    )  # fmt: skip
    return proc.returncode, proc.stdout


def chrome_args(root: str) -> list[str]:
    profile = f"{root}/{CHROME}"
    return [
        f"--user-data-dir={profile}",
        f"--disk-cache-dir={profile}/Cache",
        "--use-mock-keychain",
        "--no-first-run",
        "--no-default-browser-check",
        "about:blank",
    ]


def launches(root: str, fixture_app: str) -> list[tuple[str, list[str]]]:
    """(label, argv) for each app `reset --live` opens, in order (contract §1.2)."""
    return [
        ("FixtureApp", [OPEN, "-n", fixture_app]),
        ("TextEdit", [OPEN, "-b", TEXTEDIT_ID, f"{root}/{DOC}"]),
        ("Google Chrome (throwaway profile)", [OPEN, "-n", "-b", CHROME_ID, "--args", *chrome_args(root)]),
    ]


def process_lines(runner: Run) -> list[str]:
    """Each process's command line, pid stripped."""
    status, out = runner(list(PS_ARGV))
    if status != 0:
        raise Refused(PREFLIGHT, "could not read the process list (ps failed)")
    lines = []
    for line in out.splitlines():
        _, _, args = line.strip().partition(" ")
        lines.append(args.strip())
    return lines


def _is_main(line: str, exe: str) -> bool:
    """Any command line holding `exe` followed by a space or the end. Helpers end in another name
    (`Google Chrome Helper`), so they don't match; anything else that does errs toward refusing."""
    at = line.find(exe)
    while at != -1:
        end = at + len(exe)
        if end == len(line) or line[end] == " ":
            return True
        at = line.find(exe, at + 1)
    return False


def is_ours(line: str, root: str) -> bool:
    """The exact token `--user-data-dir=<root>/chrome-profile`, then a space or the end (contract §3.4)."""
    token = f" --user-data-dir={root}/{CHROME}"
    at = line.find(token)
    while at != -1:
        end = at + len(token)
        if end == len(line) or line[end] == " ":
            return True
        at = line.find(token, at + 1)
    return False


def preflight(lines: Sequence[str], root: str, *, clean: bool) -> None:
    """Refuse (exit 4) when a running app would make the reset unsafe or the state unknown."""
    chrome = [line for line in lines if _is_main(line, CHROME_EXE)]
    if any(is_ours(line, root) for line in chrome):
        raise Refused(PREFLIGHT, "the demo Chrome is running; quit it first (make demo never quits apps)")
    if not clean and chrome:
        raise Refused(
            PREFLIGHT, "Google Chrome is running; quit your own Chrome first (make demo never quits it)"
        )
    if any(_is_main(line, TEXTEDIT_EXE) for line in lines):
        raise Refused(PREFLIGHT, "TextEdit is running; quit it first so the demo document isn't open")
    if not clean and any(_is_main(line, FIXTURE_EXE) for line in lines):
        raise Refused(PREFLIGHT, "FixtureApp is running; quit it first so it starts fresh")
