"""Pytest plugin: tests run offline (CLAUDE.md). Loaded for every run via `-p offline_guard` in pyproject.

Patches are installed in pytest_configure (before collection) and restored in pytest_unconfigure, so
import time and session/module fixtures are covered too. There is no opt-out. `make bench` (F139) installs the
same patches through `install()`/`uninstall(token)`, which nest: only the last token restores the originals.
Only AF_UNIX sockets inside
the system temp dir may connect; DNS and other socket helpers always fail. Inner pytest sessions must run
as subprocesses (`runpytest_subprocess`); an in-process inner session would unconfigure this guard.
"""

import os
import shutil
import socket
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

MESSAGE = "tests must be offline: use FakeProvider/FakeClient"


class OfflineError(RuntimeError):
    def __init__(self) -> None:
        super().__init__(MESSAGE)


def allowed_unix_path(address: Any) -> bool:
    """True if an AF_UNIX address is a filesystem path inside the system temp dir."""
    try:
        path = os.fsdecode(address)
    except TypeError:
        return False
    if not path or path.startswith("\0"):
        return False  # empty or Linux abstract namespace
    root = os.path.realpath(tempfile.gettempdir())
    target = os.path.realpath(os.path.abspath(path))
    return os.path.commonpath([root, target]) == root


def _guarded(original: Callable[..., Any], address_index: int) -> Callable[..., Any]:
    def guard(sock: socket.socket, *args: Any, **kwargs: Any) -> Any:
        address = args[address_index] if len(args) > address_index else None
        if sock.family == socket.AF_UNIX and (address is None or allowed_unix_path(address)):
            return original(sock, *args, **kwargs)
        raise OfflineError

    return guard


def _always_offline(*args: Any, **kwargs: Any) -> Any:
    raise OfflineError


_saved: dict[tuple[Any, str], Any] = {}
_installed: dict[tuple[Any, str], Any] = {}
_tokens: list[object] = []
_pytest_token: list[object] = []
PATCHES: dict[tuple[Any, str], Callable[[Any], Any]] = {
    (socket.socket, "connect"): lambda orig: _guarded(orig, 0),
    (socket.socket, "connect_ex"): lambda orig: _guarded(orig, 0),
    (socket.socket, "sendto"): lambda orig: _guarded(orig, -1),  # sendto(data[, flags], address)
    (socket.socket, "sendmsg"): lambda orig: _guarded(orig, 3),  # sendmsg(buffers, ancdata, flags, address)
    (socket, "getaddrinfo"): lambda orig: _always_offline,
    (socket, "gethostbyname"): lambda orig: _always_offline,
    (socket, "gethostbyname_ex"): lambda orig: _always_offline,
    (socket, "gethostbyaddr"): lambda orig: _always_offline,
    (socket, "getnameinfo"): lambda orig: _always_offline,
    (socket, "getfqdn"): lambda orig: _always_offline,
    (socket, "create_connection"): lambda orig: _always_offline,
}


def install() -> object:
    """Patch the socket layer (the first install) and return a token for `uninstall`. Nesting-safe (F139):
    the originals come back only when the last token is returned, so the bench's own install never takes
    down an outer one (pytest's)."""
    if not _tokens:
        for (owner, name), make in PATCHES.items():
            original = getattr(owner, name)
            _saved[(owner, name)] = original
            _installed[(owner, name)] = make(original)
            setattr(owner, name, _installed[(owner, name)])
    token = object()
    _tokens.append(token)
    return token


def uninstall(token: object) -> None:
    """Undo one `install`. An unknown or already returned token is a ValueError."""
    if not any(known is token for known in _tokens):
        raise ValueError("not an active offline guard token")
    _tokens[:] = [known for known in _tokens if known is not token]
    if not _tokens:
        for (owner, name), original in _saved.items():
            setattr(owner, name, original)
        _saved.clear()
        _installed.clear()


def patched(installed: dict[tuple[Any, str], Any]) -> bool:
    """True if every target in `installed` is currently its guard wrapper (by identity)."""
    return bool(installed) and all(
        getattr(owner, name) is wrapper for (owner, name), wrapper in installed.items()
    )


def active() -> bool:
    """The guard is installed and every PATCHES target is still its wrapper."""
    return bool(_tokens) and set(_installed) == set(PATCHES) and patched(_installed)


def pytest_configure(config: pytest.Config) -> None:
    _pytest_token.append(install())


def pytest_unconfigure(config: pytest.Config) -> None:
    while _pytest_token:
        uninstall(_pytest_token.pop())


@pytest.fixture
def short_tmp() -> Iterator[Path]:
    """A per-test temp dir short enough for AF_UNIX paths (macOS limit 104 bytes; tmp_path is longer)."""
    path = Path(tempfile.mkdtemp(prefix="hc", dir=tempfile.gettempdir()))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)
