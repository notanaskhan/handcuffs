"""F165 test step 1: `make demo DRY=1` (offline) lists every file and app action, all paths inside the
demo folder; a dry run writes nothing and runs nothing (audit hook); LIVE gating in the Makefile.
docs/sprints/F165.md §4. Nothing here launches an app: dry runs never call `open`, and `make -n` runs
nothing."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from unit.demo.kit import make_env, snapshot

ROOT = Path(__file__).parents[2]
BANNED = sorted({
    "subprocess.Popen", "os.system", "os.posix_spawn", "os.exec", "os.spawn", "os.fork", "os.forkpty",
    "os.mkdir", "os.rmdir", "os.remove", "os.rename", "os.chmod", "os.symlink", "os.link", "os.chown",
    "os.chflags", "shutil.rmtree", "shutil.copyfile", "os.truncate", "os.utime",
})  # fmt: skip
HOOKED = f"""
import os, runpy, sys
BANNED = {BANNED!r}
WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
def hook(event, args):
    bad = event in BANNED
    if event == "open":
        mode, flags = args[1], args[2]
        bad = isinstance(mode, str) and any(c in mode for c in "wax+")
        bad = bad or (isinstance(flags, int) and bool(flags & WRITE))
    if bad:
        sys.stderr.write("AUDIT " + event + "\\n")
        os._exit(97)
sys.addaudithook(hook)
sys.argv = ["demo", *sys.argv[1:]]
runpy.run_module("hc.cli.demo", run_name="__main__", alter_sys=True)
"""


def _clean_env(**extra: str) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "LIVE", "DRY")
    }
    env.update(extra)
    return env


def _hooked(*argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-c", HOOKED, *argv], capture_output=True, text=True,
                          timeout=60, env=_clean_env(), check=False)  # fmt: skip


def _dry_lines(out: str) -> list[str]:
    return [line[5:] for line in out.splitlines() if line.startswith("DRY  ")]


def _paths_inside(lines: list[str], root: str) -> None:
    for line in lines:
        kind, _verb, rest = line.split(None, 2)
        if kind in ("file", "tree"):
            assert "/" not in rest.rstrip("/") and ".." not in rest, line  # names relative to the root
        if kind == "dir":
            assert rest.split(" (")[0] in (root, os.path.dirname(root)), line


def test_dry_reset_under_audit_hook(tmp_path: Path) -> None:
    root = os.path.realpath(tmp_path) + "/handcuffs-demo"
    before = snapshot(Path(os.path.realpath(tmp_path)))
    proc = _hooked("reset", "--root", root)
    assert proc.returncode == 0, proc.stderr
    lines = _dry_lines(proc.stdout)
    assert [line.split()[:2] for line in lines] == [
        ["dir", "create"], ["file", "write"], ["tree", "create"], ["tree", "create"], ["file", "write"],
        ["file", "write"], ["app", "launch"], ["app", "launch"], ["app", "launch"], ["app", "none"],
        ["app", "none"],
    ]  # fmt: skip
    _paths_inside(lines, root)
    chrome = next(line for line in lines if "Google Chrome" in line)
    assert f"--user-data-dir={root}/chrome-profile" in chrome.replace("'", "")
    assert "Library/Application Support/Google/Chrome" not in proc.stdout
    assert snapshot(Path(os.path.realpath(tmp_path))) == before


def test_dry_clean_under_audit_hook(tmp_path: Path) -> None:
    env = make_env(tmp_path)
    assert env.reset() == 0
    before = snapshot(env.base)
    proc = _hooked("clean", "--root", str(env.root))
    assert proc.returncode == 0, proc.stderr
    lines = _dry_lines(proc.stdout)
    removed = sorted(line.split()[2] for line in lines if line.split()[1] == "remove" and line[0] != "d")
    assert removed == ["MANIFEST.json", "chrome-profile/", "handcuffs-demo-notes.txt", "skills/"]
    assert snapshot(env.base) == before


def test_audit_hook_catches_a_write(tmp_path: Path) -> None:
    """The hook itself works: a mkdir under it stops the process before the demo module even runs."""
    root = os.path.realpath(tmp_path) + "/handcuffs-demo"
    code = HOOKED.replace("runpy.run_module", "os.mkdir(" + repr(root) + ", 0o700); runpy.run_module")
    proc = subprocess.run([sys.executable, "-B", "-c", code, "reset", "--root", root], capture_output=True,
                          text=True, timeout=60, env=_clean_env(), check=False)  # fmt: skip
    assert proc.returncode == 97 and "AUDIT os.mkdir" in proc.stderr


def test_make_demo_dry_1_with_temp_home(tmp_path: Path) -> None:
    real_home = os.environ.get("HOME", "")
    base = Path(os.path.realpath(tmp_path))
    home = base / "home"
    (home / "Library" / "Application Support").mkdir(parents=True)
    extra = {
        "HOME": str(home),
        "UV_OFFLINE": "1",
        "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", f"{real_home}/.cache/uv"),
        "UV_PYTHON_INSTALL_DIR": os.environ.get(
            "UV_PYTHON_INSTALL_DIR", f"{real_home}/.local/share/uv/python"
        ),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    before = snapshot(home)
    proc = subprocess.run(["make", "--no-print-directory", "demo", "DRY=1"], cwd=ROOT, capture_output=True,
                          text=True, timeout=180, env=_clean_env(**extra), check=False)  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    assert "--live" not in proc.stdout.splitlines()[0]
    lines = _dry_lines(proc.stdout)
    assert len(lines) == 12  # parent, root, pending manifest, 2 trees, doc, manifest, 3 apps, 2 untouched
    shown = "~/Library/Application Support/handcuffs/handcuffs-demo"
    _paths_inside(lines, shown)
    assert f"--user-data-dir={shown}/chrome-profile" in proc.stdout.replace("'", "")
    assert f"--disk-cache-dir={shown}/chrome-profile/Cache" in proc.stdout.replace("'", "")
    assert snapshot(home) == before


def _make_n(*args: str, **env: str) -> str:
    proc = subprocess.run(["make", "-n", "--no-print-directory", *args], cwd=ROOT, capture_output=True,
                          text=True, timeout=30, env=_clean_env(**env), check=True)  # fmt: skip
    return proc.stdout


@pytest.mark.parametrize("target", ["demo", "demo-clean"])
@pytest.mark.parametrize(
    "args,env",
    [((), {}), (("DRY=1",), {}), (("LIVE=1", "DRY=1"), {}), (("LIVE=0",), {}), (("LIVE=yes",), {}),
     (("LIVE=1 1",), {}), (("LIVE=",), {}), ((), {"LIVE": "1"})],
)  # fmt: skip
def test_make_stays_dry_unless_live_is_exactly_1_on_the_command_line(
    target: str, args: tuple[str, ...], env: dict[str, str]
) -> None:
    out = _make_n(target, *args, **env)
    assert "hc.cli.demo" in out and "--live" not in out


@pytest.mark.parametrize("target,command", [("demo", "reset"), ("demo-clean", "clean")])
def test_make_live_1_passes_live(target: str, command: str) -> None:
    assert f"python -m hc.cli.demo {command} --live" in _make_n(target, "LIVE=1")


@pytest.mark.parametrize("target", ["demo", "demo-clean"])
@pytest.mark.parametrize("makeflags", ["LIVE=1", "-k LIVE=1", "-- LIVE=1"])
def test_makeflags_from_the_environment_never_goes_live(target: str, makeflags: str) -> None:
    out = _make_n(target, MAKEFLAGS=makeflags)
    assert "hc.cli.demo" in out and "--live" not in out
    out = _make_n(target, "LIVE=1", MAKEFLAGS=makeflags)
    assert "--live" not in out
