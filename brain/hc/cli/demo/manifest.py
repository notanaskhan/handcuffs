"""`MANIFEST.json`: what `make demo` made (F165 contract §1.1, §3.2).

The manifest sits in a folder the user can write, so `load` treats it as untrusted: exact schema, a fixed
set of paths with fixed kinds, size and entry limits, and the owned-file checks of `hc.core.owned_file`
(regular file, no symlink, owned by us, no ACL) plus mode exactly 0600. `encode` is deterministic: sorted
keys, no timestamps, no absolute paths, so two resets write the same bytes.
"""

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, field
from typing import Any

from hc.cli.demo.layout import ALLOWED, DOC, DOC_TEXT, ENTRIES, MANIFEST, unsafe
from hc.core import owned_file
from hc.core.owned_file import FileAccess, Wording

SCHEMA = "hc.demo.manifest/1"
MAX_ENTRIES = 16
MAX_BYTES = 64 * 1024
_KEYS = {"schema", "complete", "created_parent", "entries"}
_SHA = re.compile(r"[0-9a-f]{64}")

WORDING = Wording(
    file="the demo manifest",
    folder="the demo folder",
    missing="the demo manifest is missing",
    symlink="the demo manifest must not be a symlink",
    folder_symlink="the demo folder must not be a symlink",
    unreadable="the demo manifest can't be read",
    not_regular="the demo manifest must be a regular file",
    too_large="the demo manifest is too large",
    unwritable="the demo folder can't be written",
    unsynced="the demo manifest was written but the folder could not be synced",
)


@dataclass(frozen=True, slots=True)
class Manifest:
    complete: bool
    created_parent: bool
    entries: tuple[str, ...] = field(default=tuple(p for p, _ in ENTRIES))
    shas: dict[str, str] = field(default_factory=dict)


def doc_sha() -> str:
    return hashlib.sha256(DOC_TEXT.encode("utf-8")).hexdigest()


def fresh(*, complete: bool, created_parent: bool) -> Manifest:
    """The full fixed entry set; `complete` adds the doc's checksum (contract §3.5)."""
    return Manifest(complete, created_parent, shas={DOC: doc_sha()} if complete else {})


def encode(manifest: Manifest) -> bytes:
    entries: list[dict[str, str]] = []
    for path in manifest.entries:
        entry = {"path": path, "kind": ALLOWED[path]}
        if path in manifest.shas:
            entry["sha256"] = manifest.shas[path]
        entries.append(entry)
    body = {
        "schema": SCHEMA,
        "complete": manifest.complete,
        "created_parent": manifest.created_parent,
        "entries": entries,
    }
    return (json.dumps(body, sort_keys=True, indent=1, ensure_ascii=True) + "\n").encode("ascii")


def load(folder: int) -> Manifest | None:
    """The validated manifest in the open demo folder, or None when there is none."""
    try:
        info = os.stat(MANIFEST, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) != 0o600:
        raise unsafe("the demo manifest must have mode 0600")
    raw = owned_file.read_in(folder, MANIFEST, FileAccess(), WORDING, unsafe, MAX_BYTES)
    try:
        body = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        body = None
    if body is None:
        raise unsafe("the demo manifest is not valid JSON")
    return _validate(body)


def _validate(body: Any) -> Manifest:
    if not isinstance(body, dict) or set(body) != _KEYS or body["schema"] != SCHEMA:
        raise unsafe("the demo manifest has the wrong schema")
    complete, created_parent, entries = body["complete"], body["created_parent"], body["entries"]
    if not isinstance(complete, bool) or not isinstance(created_parent, bool):
        raise unsafe("the demo manifest has the wrong schema")
    if not isinstance(entries, list):
        raise unsafe("the demo manifest has the wrong schema")
    if len(entries) > MAX_ENTRIES:
        raise unsafe(f"the demo manifest has too many entries (at most {MAX_ENTRIES})")
    paths: list[str] = []
    shas: dict[str, str] = {}
    for entry in entries:
        path = _entry(entry, shas)
        if path in paths:
            raise unsafe("the demo manifest lists a path twice")
        paths.append(path)
    return Manifest(complete, created_parent, tuple(paths), shas)


def _entry(entry: Any, shas: dict[str, str]) -> str:
    if not isinstance(entry, dict) or not {"path", "kind"} <= set(entry) <= {"path", "kind", "sha256"}:
        raise unsafe("a demo manifest entry has the wrong schema")
    path, kind = entry["path"], entry["kind"]
    if not isinstance(path, str) or ALLOWED.get(path) != kind:
        raise unsafe("the demo manifest names a path make demo never makes; delete it by hand if it's yours")
    if "sha256" in entry:
        sha = entry["sha256"]
        if kind != "file" or not isinstance(sha, str) or not _SHA.fullmatch(sha):
            raise unsafe("a demo manifest checksum is malformed")
        shas[path] = sha
    return path
