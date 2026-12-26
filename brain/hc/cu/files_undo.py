"""fix-actions (launch test 2026-12-26: "undo that" after a rename answered "I don't have a record of the last
action"): `files undo` takes back Housefly's newest recorded file change (hc.cu.files_change.Change), each
step through the same gated, ticketed path as any file step (hc.cu.files_run.run_req; nothing here touches a
file):

- rename (src -> dst): rename dst back to src's name; move: move dst back to src (its full path);
- trash (src -> its place in the Trash): `put_back` from the Trash to src (the client takes it only from the
  user's own Trash, never over an existing item);
- an approved overwrite also put the replaced item back where it was, after the move back;
- new_folder: trash the folder only while it is still empty (a stat: a folder with nothing inside);
- zip: trash the archive only while it is the same file that was made (its dev:inode from the stat right
  after it was made); a screenshot the same way would need its id: it is not taken back.
Undone in reverse order; the change leaves the record only when every step went through, and an undo is
never recorded itself. A step that can't run (changed since, gone, refused, declined) ends the undo with that
answer.
"""

import posixpath
from typing import Any

from hc.cu.actions import CuAction
from hc.cu.files import FileReq
from hc.cu.files_change import Change
from hc.providers.computer_use import CuResult
from hc.wire.cu import FileFacts

NOTHING = "Nothing to undo: Housefly hasn't changed any files in this session. Tell the user."
CHANGED = ("Not undone: {} has changed since Housefly made it (it isn't empty or isn't the same file any "
           "more), so it was left alone. Tell the user.")  # fmt: skip
CANT = "Not undone: Housefly can't take back that kind of file change. Tell the user."
DONE = "Undone: Housefly's last file change ({}) was taken back."
WHAT = {"rename": "a rename", "move": "a move", "trash": "a move to the Trash", "new_folder": "a new folder",
        "zip": "a new zip file"}  # fmt: skip


def inverse(change: Change) -> list[FileReq] | None:
    """The requests that take `change` back, in order; None when it can't be taken back."""
    if change.op in ("new_folder", "zip"):
        made = [dst for src, dst in change.moves if src is None and dst]
        return [FileReq("trash", (made[0],))] if len(made) == 1 else None
    if change.op not in ("rename", "move", "trash"):
        return None
    out: list[FileReq] = []
    for src, dst in reversed(change.moves):
        if not src or not dst:
            return None
        if change.op == "trash" or (out and change.op in ("rename", "move")):
            out.append(FileReq("put_back", (dst,), dest=src))  # from the Trash (an overwrite's old item too)
        elif change.op == "rename" and posixpath.dirname(src) == posixpath.dirname(dst):
            out.append(FileReq("rename", (dst,), name=posixpath.basename(src)))
        else:
            out.append(FileReq("move", (dst,), dest=src))
    return out


def unchanged(change: Change, facts: FileFacts) -> bool:
    """A created folder is still empty; a created zip is still the same file (its dev:inode)."""
    if len(facts.items) != 1:
        return False
    item = facts.items[0]
    if change.op == "new_folder":
        return item.kind == "folder" and item.inside == 0
    return item.kind == "file" and change.made is not None and item.id == change.made


async def run(runner: Any, cu: CuAction, toolset: str | None, shot_id: str) -> CuResult:
    from hc.cu import files_run

    record = runner.session.file_undo
    change = record[-1] if record else None
    if not isinstance(change, Change):
        return CuResult(cu.tool_id, toolset, text=NOTHING)
    steps = inverse(change)
    if steps is None:
        return CuResult(cu.tool_id, toolset, text=CANT, is_error=True)
    if change.op in ("new_folder", "zip"):
        facts = await files_run.stat_of(runner, cu, toolset, shot_id, steps[0])
        if not isinstance(facts, FileFacts):
            return (
                facts
                if isinstance(facts, CuResult)
                else CuResult(cu.tool_id, toolset, text=files_run.REHEARSED)
            )
        if not unchanged(change, facts):
            name = facts.items[0].name if facts.items else "it"
            return CuResult(cu.tool_id, toolset, text=CHANGED.format(name[:60]), is_error=True)
    for req in steps:
        got = await files_run.run_req(runner, cu, toolset, shot_id, req, record=False)
        if got.is_error or got.text == files_run.REHEARSED:
            return got
    if record and record[-1] is change:
        record.pop()
    return CuResult(cu.tool_id, toolset, text=DONE.format(WHAT.get(change.op, "a file change")))
