"""Read the routing file once, safely (F088 rev 2 items 2-4).

The file decides where prompts and keys go, so a file someone else could have written is refused. Its
folder is opened first with `O_DIRECTORY | O_NOFOLLOW` and checked through that descriptor: owned by our
uid, not group- or world-writable, no extended ACL. The file is then opened once by name relative to the
folder descriptor (`dir_fd`), with `O_NOFOLLOW` (a symlink is refused) and `O_NONBLOCK` (a FIFO can't stall
start-up), and checked with `fstat` on that same descriptor (the checks live in `core.owned_file`, with
this module's wording): a regular file of at most 64 KiB, owned by our
uid, not group- or world-writable, no extended ACL (`fs_acl`). The bytes are read from the descriptor and
parsed with stdlib `tomllib`; nothing reads the path again. Ancestors above the folder are not checked.

Errors are fixed strings that never echo file content. Each is raised outside any `except` block, so no
`__cause__`/`__context__` carries a library error: in Python 3.14 `TOMLDecodeError.doc` holds the whole
document. Docs checked 2026-12-16: https://docs.python.org/3.14/library/tomllib.html (stdlib, no new
dependency), https://docs.python.org/3.14/library/os.html#os.open and #os.fstat.
"""

import contextlib
import os
import tomllib
from pathlib import Path
from typing import Any

from hc.core.owned_file import FileAccess, StatLike, Wording, open_folder, read_in

__all__ = ["DEFAULT_PATH", "MAX_BYTES", "NO_CONFIG", "FileAccess", "RoutingError", "StatLike", "read_config"]

DEFAULT_PATH = Path.home() / "Library/Application Support/handcuffs/routing.toml"
MAX_BYTES = 64 * 1024
NO_CONFIG = (
    "no routing config: create ~/Library/Application Support/handcuffs/routing.toml with a [planner] job"
)
NOT_UTF8 = "routing config is not UTF-8"
NOT_TOML = "routing config is not valid TOML"
WORDING = Wording(
    file="routing config",
    folder="routing config folder",
    missing=NO_CONFIG,
    symlink="routing config must not be a symlink",
    folder_symlink="routing config folder must not be a symlink",
    unreadable="routing config could not be read",
    not_regular="routing config must be a regular file",
    too_large="routing config is larger than 64 KiB",
)


class RoutingError(Exception):
    """The routing config is missing or invalid. Raised only at load; the message never holds a value."""


def read_config(path: Path, access: FileAccess) -> dict[str, Any]:
    """The parsed TOML of `path`, after every folder and file check passes."""
    folder = open_folder(path.parent, access, WORDING, RoutingError)
    try:
        raw = read_in(folder, path.name, access, WORDING, RoutingError, MAX_BYTES)
    finally:
        os.close(folder)
    return _parse(raw)


def _parse(raw: bytes) -> dict[str, Any]:
    text: str | None = None
    with contextlib.suppress(UnicodeDecodeError):
        text = raw.decode("utf-8")
    if text is None:
        raise RoutingError(NOT_UTF8)
    data: dict[str, Any] | None = None
    with contextlib.suppress(tomllib.TOMLDecodeError, RecursionError):
        data = tomllib.loads(text)
    if data is None:
        raise RoutingError(NOT_TOML)
    return data
