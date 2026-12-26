"""fix-actions (launch test 2026-12-26: "undo that" after a rename answered "I don't have a record of the last
action"): `files undo` takes back Housefly's newest recorded file change (hc.cu.files_change.Change), each
step through the same gated, ticketed path as any file step (hc.cu.files_run.run_req; nothing here touches a
file). Every step acts only on the very item Housefly moved or made (security review): its dev:inode from the
record must be what the step's bound stat (or, for `put_back`, the client's own re-check) finds.

- rename (src -> dst): rename dst back to src's name; move: move dst back to src (its full path); only while
  dst is still the item that was moved;
- trash (src -> its place in the Trash): `put_back` from the Trash to src (the client takes it only from the
  user's own Trash, only the same item, never over an existing item);
- an approved overwrite's replaced item has no recorded identity: it stays in the Trash (the answer says so);
- new_folder: trash the folder only while it is still an empty folder; zip: trash the archive only while it
  is the same file that was made (its dev:inode from the stat right after it was made). A screenshot is not
  taken back.
Undone in reverse order; the change leaves the record only when every step went through, and an undo is
never recorded itself. A step that can't run (changed since, gone, refused, declined) ends the undo with that
answer.
"""

import posixpath
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from hc.cu.actions import CuAction
from hc.cu.files import FileReq
from hc.cu.files_change import Change
from hc.providers.computer_use import CuResult
from hc.wire.cu import FileFacts, FileStatItem

NOTHING = "Nothing to undo: Housefly hasn't changed any files in this session. Tell the user."
CHANGED = ("Not undone: {} has changed since Housefly worked on it (it isn't the same item, or a new folder "
           "isn't empty any more), so it was left alone. Tell the user.")  # fmt: skip
CANT = "Not undone: Housefly can't take back that kind of file change. Tell the user."
DONE = "Undone: Housefly's last file change ({}) was taken back."
LEFT = " The item it had replaced is still in the Trash."
WHAT = {"rename": "a rename", "move": "a move", "trash": "a move to the Trash", "new_folder": "a new folder",
        "zip": "a new zip file"}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Step:
    req: FileReq
    expect: str | None = None  # the dev:inode the bound stat must find (rename, move, made items)
    empty: bool = False  # a made folder: still empty
    items: tuple[FileStatItem, ...] = ()  # put_back: the trashed item as judged (the client re-checks it)


def inverse(change: Change) -> tuple[list[Step], bool] | None:
    """The steps that take `change` back, in order, and whether a replaced item stays in the Trash; None when
    it can't be taken back."""
    if change.op in ("new_folder", "zip"):
        made = [dst for src, dst in change.moves if src is None and dst]
        if len(made) != 1 or (change.op == "zip" and change.made is None):
            return None
        return [Step(FileReq("trash", (made[0],)), change.made, change.op == "new_folder")], False
    if change.op not in ("rename", "move", "trash"):
        return None
    known = change.items + (None,) * (len(change.moves) - len(change.items))
    out: list[Step] = []
    left = False
    for (src, dst), item in reversed(list(zip(change.moves, known, strict=True))):
        if not src or not dst:
            return None
        if item is None:
            if change.op != "trash" and out:  # an overwrite's replaced item: no identity, it stays
                left = True
                continue
            return None
        if change.op == "trash" or out:
            name = posixpath.basename(dst)
            judged = item.model_copy(update={"path": dst, "name": name})
            out.append(Step(FileReq("put_back", (dst,), dest=src), items=(judged,)))
        elif change.op == "rename" and posixpath.dirname(src) == posixpath.dirname(dst):
            out.append(Step(FileReq("rename", (dst,), name=posixpath.basename(src)), item.id))
        else:
            out.append(Step(FileReq("move", (dst,), dest=src), item.id))
    return (out, left) if out else None


def _check(step: Step) -> Callable[[FileFacts], str | None] | None:
    if step.expect is None and not step.empty:
        return None

    def check(facts: FileFacts) -> str | None:
        item = facts.items[0] if len(facts.items) == 1 else None
        same = item is not None and (step.expect is None or item.id == step.expect)
        if same and step.empty:
            same = item is not None and item.kind == "folder" and item.inside == 0
        return None if same else CHANGED.format((item.name if item else "it")[:60])

    return check


async def run(runner: Any, cu: CuAction, toolset: str | None, shot_id: str) -> CuResult:
    from hc.cu import files_run

    record = runner.session.file_undo
    change = record[-1] if record else None
    if not isinstance(change, Change):
        return CuResult(cu.tool_id, toolset, text=NOTHING)
    plan = inverse(change)
    if plan is None:
        return CuResult(cu.tool_id, toolset, text=CANT, is_error=True)
    steps, left = plan
    for step in steps:
        got = await files_run.run_req(runner, cu, toolset, shot_id, step.req, record=False,
                                      check=_check(step), items=list(step.items))  # fmt: skip
        if got.is_error or got.text == files_run.REHEARSED:
            return got
    if record and record[-1] is change:
        record.pop()
    done = DONE.format(WHAT.get(change.op, "a file change")) + (LEFT if left else "")
    return CuResult(cu.tool_id, toolset, text=done)
