"""What `reset` and `clean` will do, as one ordered list (F165 contract §1.3, §3.5).

`survey` only reads. The dry run prints the list `reset_plan`/`clean_plan` return; the live run executes
that same list (`execute.py`), so the two can't drift.
"""

import hashlib
import os
import shlex
from dataclasses import dataclass

from hc.cli.demo import apps, fsops, manifest
from hc.cli.demo.layout import (
    ALLOWED,
    CHROME,
    DOC,
    ENTRIES,
    MANIFEST,
    SKILLS,
    TOLERATED,
    Refused,
    RootState,
    unsafe,
)
from hc.core import owned_file
from hc.core.owned_file import FileAccess

_DOC_LIMIT = 1024 * 1024


@dataclass(frozen=True, slots=True)
class Survey:
    state: RootState
    manifest: manifest.Manifest | None
    names: tuple[str, ...]
    doc_changed: bool
    folder: int | None = None  # the root, opened once by survey and used by execute; cli closes it


@dataclass(frozen=True, slots=True)
class Step:
    op: str  # mkdir-parent mkdir-root manifest-pending remove remove-plain tree-create doc-write
    # manifest-final launch none rmdir-root rmdir-parent keep
    name: str = ""
    argv: tuple[str, ...] = ()


def survey(state: RootState) -> Survey:
    """Read-only look at the demo folder; refuses (exit 3) on anything that isn't what we made. The
    root's descriptor stays open in the result (security review LOW 6: execute works through the same
    descriptor, so swapping an ancestor after the checks can't redirect the writes)."""
    if not state.exists:
        return Survey(state, None, (), False)
    folder = owned_file.open_folder(state.root, FileAccess(), manifest.WORDING, unsafe)
    try:
        names = tuple(sorted(os.listdir(folder)))
        found = manifest.load(folder)
        listed = found.entries if found else ()
        for name in listed:
            fsops.check_entry(folder, name, ALLOWED[name])
        for name in (*fsops.leftovers(list(names)), *([TOLERATED] if TOLERATED in names else [])):
            if fsops.state(folder, name) != "file":
                raise unsafe(f"{name} in the demo folder is not a regular file; move it out first")
        changed = found is not None and DOC in found.shas and _doc_sha(folder) not in (None, found.shas[DOC])
    except BaseException:
        os.close(folder)
        raise
    return Survey(state, found, names, changed, folder)


def _doc_sha(folder: int) -> str | None:
    if fsops.state(folder, DOC) != "file":
        return None
    try:
        raw = owned_file.read_in(folder, DOC, FileAccess(), manifest.WORDING, unsafe, _DOC_LIMIT)
    except Refused:  # too large or unreadable: reported as changed, removed all the same
        return "changed"
    return hashlib.sha256(raw).hexdigest()


def unlisted(found: Survey) -> list[str]:
    listed = found.manifest.entries if found.manifest else ()
    return fsops.unlisted(list(found.names), listed)


def reset_plan(found: Survey, fixture_app: str) -> list[Step]:
    if extra := unlisted(found):
        raise unsafe(f"the demo folder holds {len(extra)} item(s) make demo didn't make; move them out first")
    steps: list[Step] = []
    if found.state.parent_missing:
        steps.append(Step("mkdir-parent"))
    if not found.state.exists:
        steps.append(Step("mkdir-root"))
    if found.manifest is None:
        steps.append(Step("manifest-pending", MANIFEST))
    steps += [Step("remove-plain", n) for n in fsops.leftovers(list(found.names))]
    steps += [Step("remove", name) for name, _ in ENTRIES if name in found.names]
    steps += [Step("tree-create", CHROME), Step("tree-create", SKILLS), Step("doc-write", DOC)]
    steps.append(Step("manifest-final", MANIFEST))
    steps += [
        Step("launch", label, tuple(argv)) for label, argv in apps.launches(found.state.root, fixture_app)
    ]
    steps += [Step("none", "Notes"), Step("none", "Granola")]
    return steps


def clean_plan(found: Survey, *, default_root: bool) -> list[Step]:
    """`default_root`: the root is the default one under ~/Library/Application Support/handcuffs. Only then
    may a recorded `created_parent` remove that `handcuffs` folder (a manifest can be forged)."""
    if found.manifest is None:
        if [n for n in found.names if n != TOLERATED]:
            raise unsafe(
                "the demo folder has no manifest, so make demo can't tell what's its own; nothing removed"
            )
        return []
    extra = unlisted(found)
    steps = [Step("remove-plain", n) for n in fsops.leftovers(list(found.names))]
    steps += [Step("remove", name) for name in found.manifest.entries if name in found.names]
    steps.append(Step("remove-plain", MANIFEST))
    steps += [Step("keep", name) for name in extra]
    if not extra:
        if TOLERATED in found.names:
            steps.append(Step("remove-plain", TOLERATED))
        steps.append(Step("rmdir-root"))
        if found.manifest.created_parent and default_root:
            steps.append(Step("rmdir-parent"))
    return steps


_NONE = {
    "Notes": "not touched (ADR 0034: no app scripting; the take makes its own note with cmd+n)",
    "Granola": "not touched (the demo task only opens it)",
}


def describe(step: Step, root: str, shown_root: str) -> str:
    """One output line, without the DRY/DO prefix (contract §1.5)."""
    kind = ALLOWED.get(step.name)
    match step.op:
        case "mkdir-parent":
            return f"dir   create  {os.path.dirname(shown_root)}"
        case "mkdir-root":
            return f"dir   create  {shown_root}"
        case "manifest-pending":
            return f"file  write   {MANIFEST} (pending, lists every entry first)"
        case "remove" if kind == "tree":
            return f"tree  remove  {step.name}/"
        case "remove" | "remove-plain":
            return f"file  remove  {step.name}"
        case "tree-create":
            return f"tree  create  {step.name}/"
        case "doc-write" | "manifest-final":
            return f"file  write   {step.name}"
        case "launch":
            shown = [a.replace(root, shown_root) for a in step.argv]
            return f"app   launch  {step.name}: {shlex.join(shown)}"
        case "none":
            return f"app   none    {step.name}: {_NONE[step.name]}"
        case "rmdir-root":
            return f"dir   remove  {shown_root} (if empty)"
        case "rmdir-parent":
            return f"dir   remove  {os.path.dirname(shown_root)} (made by make demo; if empty)"
        case "keep":
            return f"keep          {step.name} (not made by make demo; left in place)"
    raise ValueError(step.op)
