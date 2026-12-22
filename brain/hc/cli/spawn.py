"""The client helper: where it is, whether to trust it, and how it is spawned with its token (F029).

Spawning (docs checked 2026-12-17, Python 3.14): subprocess.Popen with an argument list, shell=False, an
absolute path (so no PATH search), close_fds=True and pass_fds=(token read end,), no preexec_fn: CPython's
_posixsubprocess forks and execs in C, so no Python runs between fork and exec while we hold the listener.
https://docs.python.org/3.14/library/subprocess.html#subprocess.Popen
os.pipe() fds are non-inheritable (PEP 446); pass_fds re-enables only the read end, in the child only.
os.pipe2 is not available on macOS. https://docs.python.org/3.14/library/os.html#os.pipe
start_new_session=True makes the child call setsid() before exec (in C, like the rest of the spawn), so it has
no controlling terminal and can't TIOCSTI an answer into a Live confirm card (ADR 0046 addendum). An app
tree's client keeps the tree's session and process group instead (`own_session`; ADR 0032).
"""

import asyncio
import fcntl
import os
import stat
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

CLIENT_ENV_KEEP = ("HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE")  # never keys, PATH or DYLD_*
_APP_BUILD = Path(__file__).resolve().parents[3] / "app" / ".build"
# F159: in the release bundle this file is X.app/Contents/Resources/brain/python/lib/python3.14/site-packages/
# hc/cli/spawn.py, and the signed client is X.app/Contents/MacOS/hc-client.
_BUNDLE_TAIL = ("Contents", "Resources", "brain", "python", "lib")


def bundled_client(spawn_file: Path) -> tuple[Path, ...]:
    """The bundle's hc-client when `spawn_file` sits in the release bundle layout, else nothing."""
    parents = spawn_file.parents
    if len(parents) < 10 or parents[2].name != "site-packages" or not parents[3].name.startswith("python3"):
        return ()
    contents = parents[8]
    if tuple(p.name for p in (contents, parents[7], parents[6], parents[5], parents[4])) != _BUNDLE_TAIL:
        return ()
    if parents[9].suffix != ".app":
        return ()
    return (contents / "MacOS" / "hc-client",)


CLIENT_CANDIDATES = (
    *bundled_client(Path(__file__).resolve()),
    _APP_BUILD / "debug" / "hc-client",
    _APP_BUILD / "release" / "hc-client",
)
DEFAULT_RUN_DIR = Path.home() / "Library/Application Support/handcuffs/run"
APP_STOP_ENV = "HC_APP_STOP_FD"  # F101: the menu-bar app's stop line, passed through to the client only
REAP_S = 1.0
CLOSE_GRACE_S = 1.0  # a connected client leaves on the brain's EOF (F033) well within this
POLL_S = 0.01


class Child(Protocol):
    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...


Spawner = Callable[[Path, dict[str, str], int], Child]


def client_path(env: Mapping[str, str], candidates: tuple[Path, ...] = CLIENT_CANDIDATES) -> Path | None:
    """HC_CLIENT_PATH (absolute only), else the package build next to this checkout. Never a PATH lookup."""
    override = env.get("HC_CLIENT_PATH")
    if override is not None:
        path = Path(override)
        return path if path.is_absolute() else None
    return next((p for p in candidates if p.is_absolute() and p.is_file()), None)


def client_env(
    token_fd: int, socket: Path, base: Mapping[str, str], private_app: str | None = None,
    release_replay: bool = True, app_stop_fd: int | None = None,
) -> dict[str, str]:  # fmt: skip
    """The child's whole environment: a few home/locale keys, the token fd number and the socket path, plus
    Private mode's one app (F042) when the run is private, and HC_NO_RELEASE_REPLAY=1 for
    `--no-release-replay` (F033, ADR 0011). HC_PRIVATE_APP and HC_NO_RELEASE_REPLAY are only ever written
    here, from the session, never copied from (or read out of) the parent's environment.
    F101 (ADR 0032): in an app tree, HC_APP_STOP_FD names the menu-bar app's stop line, written here only
    from the fd `hc session` validated (never copied from `base`); `spawn_client` passes that fd on."""
    env = {key: base[key] for key in CLIENT_ENV_KEEP if key in base}
    env["HC_SESSION_TOKEN_FD"] = str(token_fd)
    env["HC_SOCKET"] = str(socket)
    if private_app is not None:
        env["HC_PRIVATE_APP"] = private_app
    if not release_replay:
        env["HC_NO_RELEASE_REPLAY"] = "1"
    if app_stop_fd is not None:
        if app_stop_fd < 3 or app_stop_fd == token_fd:
            raise ValueError("the app stop line must be a separate fd >= 3")
        env[APP_STOP_ENV] = str(app_stop_fd)
    return env


def inherited_fds(env: Mapping[str, str], token_fd: int) -> tuple[int, ...]:
    """The fds the client inherits: the token's read end, plus the app's stop line in an app tree (F101).
    Only `client_env` writes APP_STOP_ENV, so this reads back what the session validated."""
    stop = env.get(APP_STOP_ENV)
    return (token_fd,) if stop is None else (token_fd, int(stop))


def own_session(env: Mapping[str, str]) -> bool:
    """Whether the client leads its own session: always, except in an app tree (APP_STOP_ENV, written only by
    `client_env` from the fd `hc session` validated). There the app signals the tree's process group to stop
    it (ADR 0032), and the brain was spawned with POSIX_SPAWN_SETSID, so the tree has no controlling terminal
    to type into and no terminal prompt to answer (AppTreePrompter)."""
    return APP_STOP_ENV not in env


def spawn_client(
    path: Path, env: dict[str, str], token_fd: int, *, stdout: Any = subprocess.DEVNULL
) -> Child:
    if not path.is_absolute():
        raise ValueError("the client path must be absolute")
    return subprocess.Popen([str(path)], env=env, pass_fds=inherited_fds(env, token_fd), close_fds=True,
                            shell=False, stdin=subprocess.DEVNULL, stdout=stdout,
                            start_new_session=own_session(env))  # fmt: skip


def start_client(
    path: Path, token: str, socket: Path, spawn: Spawner, base_env: Mapping[str, str],
    private_app: str | None = None, release_replay: bool = True, app_stop_fd: int | None = None,
) -> Child:  # fmt: skip
    """Writes the token + newline into a fresh pipe and closes the write end, then spawns with only the
    read end inherited (named by HC_SESSION_TOKEN_FD, always >= 3) and closes the parent's copy of it."""
    read_fd, write_fd = os.pipe()
    try:
        if read_fd < 3:  # stdin/stdout/stderr were closed: never hand the client one of 0-2
            moved = fcntl.fcntl(read_fd, fcntl.F_DUPFD_CLOEXEC, 3)
            os.close(read_fd)
            read_fd = moved
        data = (token + "\n").encode("ascii")
        written = 0
        while written < len(data):
            written += os.write(write_fd, data[written:])
        os.close(write_fd)
        write_fd = -1
        env = client_env(read_fd, socket, base_env, private_app, release_replay, app_stop_fd)
        return spawn(path, env, read_fd)
    finally:
        if write_fd >= 0:
            os.close(write_fd)
        os.close(read_fd)


async def exit_within(child: Child, seconds: float | None) -> int | None:
    loop = asyncio.get_running_loop()
    deadline = None if seconds is None else loop.time() + seconds
    while (code := child.poll()) is None:
        if deadline is not None and loop.time() >= deadline:
            return None
        await asyncio.sleep(POLL_S)
    return code


async def reap(child: Child, grace_s: float = 0.0) -> None:
    """Wait up to `grace_s` for the child to exit on its own (its session was closed first: batch A fix),
    then SIGTERM, then SIGKILL after REAP_S."""
    if grace_s > 0 and await exit_within(child, grace_s) is not None:
        return
    if child.poll() is not None:
        return
    child.terminate()
    if await exit_within(child, REAP_S) is None:
        child.kill()
        await exit_within(child, REAP_S)


def usable(path: Path) -> bool:
    return path.is_absolute() and path.is_file() and os.access(path, os.X_OK)


def trusted_client(path: Path) -> bool:
    """The binary and its directory are ours and not group- or world-writable, whether the path came from
    HC_CLIENT_PATH or the default build path (security review LOW). It inherits the terminal's
    Accessibility trust, so nobody else may be able to swap it. HC_CLIENT_PATH should move to user config
    (with the same check) when config lands."""
    for item in (path, path.parent):
        try:
            info = os.stat(item)
        except OSError:
            return False
        if info.st_uid != os.getuid() or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return False
    return True
