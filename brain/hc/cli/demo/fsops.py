"""Checked file operations inside the open demo folder (F165 contract §3.3, §3.5).

Every call works relative to the demo folder's descriptor and never follows a symlink. A listed file is
removed or overwritten whatever its content (TextEdit edits it during a take); a listed tree only when it
is a real folder holding the exact marker bytes. Writes go through `hc.core.owned_file.write_atomic`
(0600 temp, renameat over the old file, folder fsync).
"""

import os
import re
import shutil
import stat
from typing import Literal

from hc.cli.demo.layout import MANIFEST, MARKER, MARKER_BYTES, TEMP, TOLERATED, Kind, unsafe
from hc.cli.demo.manifest import WORDING
from hc.core import owned_file
from hc.core.owned_file import FileAccess, Wording

_MARKER_WORDING = Wording(
    file="the make demo marker",
    folder="a demo folder entry",
    missing="the make demo marker is missing",
    symlink="the make demo marker must not be a symlink",
    folder_symlink="a demo folder entry must not be a symlink",
    unreadable="the make demo marker can't be read",
    not_regular="the make demo marker must be a regular file",
    too_large="the make demo marker has the wrong content",
)

# owned_file.write_atomic names its temp `.<stem>.<hex>.tmp`; the marker `.handcuffs-demo` has an empty stem.
_MARKER_TEMP = re.compile(r"\.\.[0-9a-f]{16}\.tmp")

type State = Literal["missing", "file", "dir", "other"]


def state(folder: int, name: str) -> State:
    try:
        mode = os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode
    except FileNotFoundError:
        return "missing"
    if stat.S_ISREG(mode):
        return "file"
    return "dir" if stat.S_ISDIR(mode) else "other"


def check_entry(folder: int, name: str, kind: Kind) -> bool:
    """True when the entry exists and is ours to remove; False when it is missing (a no-op). Raises when
    it exists but isn't what we made: a symlink, a file where a tree belongs, or a tree without our marker."""
    found = state(folder, name)
    if found == "missing":
        return False
    if kind == "file":
        if found != "file":
            raise unsafe(f"{name} in the demo folder is not a regular file; move it out first")
        return True
    if found != "dir":
        raise unsafe(f"{name} in the demo folder is not a real folder; move it out first")
    if not _marker_ok(folder, name):
        raise unsafe(f"{name} in the demo folder has no make demo marker; move it out first")
    return True


def _marker_ok(folder: int, name: str) -> bool:
    """The exact marker, or what a crash inside `make_tree` leaves of ours: an empty tree, or one holding
    only temp files of the marker's atomic write (`..<16 hex>.tmp`). Anything else in an unmarked tree
    means it isn't ours."""
    tree = owned_file.open_folder(name, FileAccess(), _MARKER_WORDING, unsafe, dir_fd=folder)
    try:
        if state(tree, MARKER) != "file":
            names = os.listdir(tree)
            return all(_MARKER_TEMP.fullmatch(n) and state(tree, n) == "file" for n in names)
        raw = owned_file.read_in(tree, MARKER, FileAccess(), _MARKER_WORDING, unsafe, len(MARKER_BYTES))
    finally:
        os.close(tree)
    return raw == MARKER_BYTES


def remove_entry(folder: int, name: str, kind: Kind) -> None:
    if not check_entry(folder, name, kind):
        return
    if kind == "file":
        os.unlink(name, dir_fd=folder)
        return
    if not shutil.rmtree.avoids_symlink_attacks:
        raise unsafe("this Python can't remove folders without following symlinks; nothing removed")
    shutil.rmtree(name, dir_fd=folder)


def remove_plain(folder: int, name: str) -> None:
    """A top-level regular file we may remove (manifest, a temp leftover, .DS_Store); missing is a no-op."""
    found = state(folder, name)
    if found == "file":
        os.unlink(name, dir_fd=folder)
    elif found != "missing":
        raise unsafe(f"{name} in the demo folder is not a regular file; move it out first")


def make_tree(folder: int, name: str) -> None:
    os.mkdir(name, 0o700, dir_fd=folder)
    tree = owned_file.open_folder(name, FileAccess(), WORDING, unsafe, dir_fd=folder)
    try:
        write_atomic(tree, MARKER, MARKER_BYTES)
    finally:
        os.close(tree)


def write_atomic(folder: int, name: str, data: bytes) -> None:
    owned_file.write_atomic(folder, name, data, FileAccess(), WORDING, unsafe)


def leftovers(names: list[str]) -> list[str]:
    """Temp files an interrupted write of ours left behind."""
    return sorted(n for n in names if TEMP.fullmatch(n))


def unlisted(names: list[str], listed: tuple[str, ...]) -> list[str]:
    """Top-level names that aren't ours: never removed (contract §3.3)."""
    ours = {MANIFEST, TOLERATED, *listed}
    return sorted(n for n in names if n not in ours and not TEMP.fullmatch(n))
