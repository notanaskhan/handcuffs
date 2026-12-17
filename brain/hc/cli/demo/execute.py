"""Runs a confirmed plan (F165 contract §1.3, §3.5). Only called after the typed `y`.

Writes happen under umask 0o077 with explicit 0700/0600 modes. Order keeps a crash recoverable: the old
manifest stays until the final one replaces it (a first run writes a pending manifest listing every
entry before making any), so the next reset always knows every path that can exist.
"""

import errno
import os
from collections.abc import Callable

from hc.cli.demo import apps, fsops, manifest
from hc.cli.demo.layout import ALLOWED, DOC_TEXT, LAUNCH_FAILED, MANIFEST, Refused, unsafe
from hc.cli.demo.plan import Step, Survey
from hc.core import owned_file
from hc.core.owned_file import FileAccess

type Say = Callable[[str], None]


def run_steps(
    steps: list[Step], found: Survey, runner: apps.Run, say: Say, describe: Callable[[Step], str]
) -> None:
    root = found.state.root
    created_parent = found.manifest.created_parent if found.manifest else found.state.parent_missing
    old = os.umask(0o077)
    opened: int | None = None  # only when the root was made by this run; else the survey's descriptor
    try:
        for step in steps:
            if step.op in ("launch", "none"):
                continue
            if step.op not in _PATH_OPS and found.folder is None and opened is None:
                opened = owned_file.open_folder(root, FileAccess(), manifest.WORDING, unsafe)
            folder = found.folder if found.folder is not None else opened
            _fs_step(step, root, folder, created_parent, say)
            say(f"DO   {describe(step)}")
    finally:
        os.umask(old)
        if opened is not None:
            os.close(opened)
    for step in steps:
        if step.op == "launch":
            status, _ = runner(list(step.argv))
            if status != 0:
                raise Refused(LAUNCH_FAILED, f"opening {step.name} failed; the demo folder is reset")
            say(f"DO   {describe(step)}")


_PATH_OPS = frozenset({"mkdir-parent", "mkdir-root", "rmdir-root", "rmdir-parent"})


def _fs_step(step: Step, root: str, folder: int | None, created_parent: bool, say: Say) -> None:
    if step.op == "mkdir-parent":
        os.mkdir(os.path.dirname(root), 0o700)
        return
    if step.op == "mkdir-root":
        os.mkdir(root, 0o700)
        return
    if step.op in ("rmdir-root", "rmdir-parent"):
        _rmdir_if_empty(root if step.op == "rmdir-root" else os.path.dirname(root), say)
        return
    assert folder is not None
    pending = manifest.fresh(complete=False, created_parent=created_parent)
    final = manifest.fresh(complete=True, created_parent=created_parent)
    match step.op:
        case "manifest-pending":
            fsops.write_atomic(folder, MANIFEST, manifest.encode(pending))
        case "remove":
            fsops.remove_entry(folder, step.name, ALLOWED[step.name])
        case "remove-plain":
            fsops.remove_plain(folder, step.name)
        case "tree-create":
            fsops.make_tree(folder, step.name)
        case "doc-write":
            fsops.write_atomic(folder, step.name, DOC_TEXT.encode("utf-8"))
        case "manifest-final":
            fsops.write_atomic(folder, MANIFEST, manifest.encode(final))
        case "keep":
            pass
        case _:
            raise ValueError(step.op)


def _rmdir_if_empty(path: str, say: Say) -> None:
    try:
        os.rmdir(path)
    except OSError as err:
        if err.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
            raise
        say("note: a folder was not empty (or already gone), so it was left as it is")
