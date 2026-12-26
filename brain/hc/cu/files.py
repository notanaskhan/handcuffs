"""file-tools (ADR 0079): the `files` custom tool's input as a typed, bounds-checked `FileReq`.

Actions: `list {folder}` (names, kinds, sizes, dates; read-only), `reveal {path}`, `open {path}`,
`new_folder {path}`, `move {from, to}`, `rename {path, name}`, `zip {path}`, `trash {paths}` (to the Trash,
never a permanent delete), `screenshot {to_folder?, window?}`, `undo {}` (fix-actions: Housefly's newest file
change in this session, taken back by hc.cu.files_undo).

The brain only checks a path's text here: one line, printable, at most PATH_MAX characters, `~`, `~/…`, a
relative path (under home) or an absolute one, with no empty, `.` or `..` component, no hidden (dot) component
and no `Library` right under home. The client resolves every path for real (symlinks included) and confines
it to the user's home folder (ADR 0079 § 2); this is only the first, cheap fence. A bad input is CuParseError
with fixed text (never the input echoed back).
"""

import unicodedata
from dataclasses import dataclass
from typing import Any

from hc.cu.errors import CuParseError

ACTIONS = ("list", "reveal", "open", "new_folder", "move", "rename", "zip", "trash", "screenshot", "undo")
WINDOWS = ("front", "screen")
PATH_MAX, NAME_MAX, PATHS_MAX = 1024, 255, 100
DEFAULT_SHOT_FOLDER = "~/Desktop"
# The keys each action takes (besides `action`): (required, optional)
_SHAPES: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "list": (frozenset({"folder"}), frozenset()),
    "reveal": (frozenset({"path"}), frozenset()),
    "open": (frozenset({"path"}), frozenset()),
    "new_folder": (frozenset({"path"}), frozenset()),
    "move": (frozenset({"from", "to"}), frozenset()),
    "rename": (frozenset({"path", "name"}), frozenset()),
    "zip": (frozenset({"path"}), frozenset()),
    "trash": (frozenset({"paths"}), frozenset()),
    "screenshot": (frozenset(), frozenset({"to_folder", "window"})),
    "undo": (frozenset(), frozenset()),  # fix-actions: Housefly's newest file change, taken back (files_undo)
}
BAD_PATH = "Error: a path must be one line inside your home folder (no hidden files, no Library)."


@dataclass(frozen=True, slots=True)
class FileReq:
    op: str
    paths: tuple[str, ...]  # list: the folder; move: the item; screenshot: the folder it goes into
    dest: str | None = None  # move: the destination folder (or full path)
    name: str | None = None  # rename: the new name
    window: str | None = None  # screenshot: front | screen


def _visible(text: str) -> bool:
    """No control or format characters (bidi overrides, zero-width), no line breaks."""
    return all(unicodedata.category(c)[0] != "C" for c in text)


def check_path(value: Any) -> str:
    """The path as given when its text is acceptable; else CuParseError (fixed text)."""
    if type(value) is not str or not value.strip() or len(value) > PATH_MAX or not _visible(value):
        raise CuParseError(BAD_PATH)
    if value == "~":
        return value
    if value.startswith("~"):
        if not value.startswith("~/"):
            raise CuParseError(BAD_PATH)  # ~user: another user's home
        rest, under_home = value[2:], True
    elif value.startswith("/"):
        rest, under_home = value[1:], False
    else:
        rest, under_home = value, True
    parts = rest.split("/")
    if len(parts) > 1 and parts[-1] == "":
        parts = parts[:-1]  # one trailing slash
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        raise CuParseError(BAD_PATH)
    if under_home and parts[0].casefold() == "library":
        raise CuParseError(BAD_PATH)
    return value


def check_name(value: Any) -> str:
    if (type(value) is not str or not value.strip() or len(value) > NAME_MAX or not _visible(value)
            or "/" in value or ":" in value or value.startswith(".")):  # fmt: skip
        raise CuParseError("Error: name must be a plain file name (no /, no :, not hidden).")
    return value


def request(data: dict[str, Any]) -> FileReq:
    action = data.get("action")
    if type(action) is not str or action not in _SHAPES:
        raise CuParseError("Error: action must be one of " + ", ".join(ACTIONS) + ".")
    required, optional = _SHAPES[action]
    keys = set(data) - {"action"}
    if not required <= keys or keys - required - optional:
        raise CuParseError(f"Error: {action} takes " + (", ".join(sorted(required | optional)) or "nothing")
                           + ".")  # fmt: skip
    if action == "undo":
        return FileReq(action, ())
    if action == "list":
        return FileReq(action, (check_path(data["folder"]),))
    if action == "move":
        return FileReq(action, (check_path(data["from"]),), dest=check_path(data["to"]))
    if action == "rename":
        return FileReq(action, (check_path(data["path"]),), name=check_name(data["name"]))
    if action == "trash":
        paths = data["paths"]
        if not isinstance(paths, list) or not 1 <= len(paths) <= PATHS_MAX:
            raise CuParseError(f"Error: paths must list 1 to {PATHS_MAX} paths.")
        checked = tuple(check_path(p) for p in paths)
        if len(set(checked)) != len(checked):
            raise CuParseError("Error: paths must not repeat.")
        return FileReq(action, checked)
    if action == "screenshot":
        window = data.get("window", "front")
        if window not in WINDOWS:
            raise CuParseError("Error: window must be front or screen.")
        return FileReq(action, (check_path(data.get("to_folder", DEFAULT_SHOT_FOLDER)),), window=window)
    return FileReq(action, (check_path(data["path"]),))
