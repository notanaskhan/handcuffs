"""What `make demo` owns, where it lives, and the root guard (F165 contract §1.1, §3.1).

Everything the demo makes sits in one folder whose last component is exactly `handcuffs-demo`. The set of
names inside it is fixed here; nothing else is ever created, overwritten or removed.
"""

import os
import re
import stat
from dataclasses import dataclass
from typing import Literal

ROOT_NAME = "handcuffs-demo"
MANIFEST = "MANIFEST.json"
DOC = "handcuffs-demo-notes.txt"
CHROME = "chrome-profile"
SKILLS = "skills"
MARKER = ".handcuffs-demo"
MARKER_BYTES = b"handcuffs-demo: a throwaway folder made by make demo; make demo-clean removes it\n"
DOC_TEXT = (
    "handcuffs-demo\n"
    "A throwaway document made by make demo. make demo resets it; make demo-clean removes it.\n"
    "\n"
)
TOLERATED = ".DS_Store"  # Finder may drop one; removed only by clean, just before the root itself

type Kind = Literal["file", "tree"]
ENTRIES: tuple[tuple[str, Kind], ...] = ((DOC, "file"), (CHROME, "tree"), (SKILLS, "tree"))
ALLOWED: dict[str, Kind] = dict(ENTRIES)
# Temp names left by an interrupted owned_file.write_atomic of one of our two files.
TEMP = re.compile(r"\.(MANIFEST|handcuffs-demo-notes)\.[0-9a-f]{16}\.tmp")

FIXTURE_APP = os.path.join("app", ".build", "FixtureApp.app")
APP_SUPPORT = os.path.join("Library", "Application Support")

# Exit codes (contract §1.4).
OK, BAD_ARGS, UNSAFE, PREFLIGHT, NOT_CONFIRMED, LAUNCH_FAILED = 0, 2, 3, 4, 5, 6


class Refused(Exception):
    """A refusal with its exit code. The message names the rule and the fix, never a value."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def unsafe(message: str) -> Refused:
    return Refused(UNSAFE, message)


def default_root(home: str) -> str:
    return os.path.join(home, APP_SUPPORT, "handcuffs", ROOT_NAME)


@dataclass(frozen=True, slots=True)
class RootState:
    root: str
    exists: bool
    parent_missing: bool  # the one level `reset` may create (recorded as created_parent)


def _is_real_dir(path: str) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def guard_root(root: str, home: str, repo: str) -> RootState:
    """Check `root` before anything reads or writes under it (contract §3.1)."""
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in root):
        raise unsafe("the demo folder path must not contain control characters")
    if not os.path.isabs(root) or os.path.basename(root) != ROOT_NAME:
        raise unsafe(f"the demo folder must be an absolute path ending in /{ROOT_NAME}")
    if os.path.realpath(root) != root:
        raise unsafe("the demo folder path must have no symlinks, '..' or extra slashes; use its real path")
    if root in ("/", os.path.normpath(home)) or os.path.commonpath([root, os.path.realpath(repo)]) == root:
        raise unsafe("the demo folder can't be / , your home folder or a folder holding the repo")
    parent = os.path.dirname(root)
    parent_missing = not os.path.lexists(parent)
    if parent_missing and not _is_real_dir(os.path.dirname(parent)):
        raise unsafe("the demo folder's grandparent must exist; make demo creates at most one level")
    if not parent_missing and not _is_real_dir(parent):
        raise unsafe("the demo folder's parent must be a real folder")
    exists = os.path.lexists(root)
    if exists:
        info = os.lstat(root)
        if not stat.S_ISDIR(info.st_mode):
            raise unsafe("the demo folder must be a real folder, not a symlink or a file")
        if info.st_uid != os.getuid():
            raise unsafe("the demo folder must be owned by you")
        if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise unsafe("the demo folder must not be group- or world-writable")
    return RootState(root, exists, parent_missing)


def tilde(path: str, home: str) -> str:
    """`path` with the home folder shown as `~`, for output."""
    home = os.path.normpath(home)
    if path == home or path.startswith(home + os.sep):
        return "~" + path[len(home) :]
    return path
