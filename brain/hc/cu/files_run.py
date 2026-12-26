"""file-tools (ADR 0079): one `files` call, end to end, through the same path as every step.

1. A change that needs facts (trash, move, rename, open) first runs the read-only `stat` step (gated as
   `file_read`, ticketed, the client resolves and confines the paths): how many items exist, their folder's
   name, whether the destination exists (overwrite), whether the item is runnable (an app bundle, installer,
   disk image, script or executable). A missing or off-limits path ends the call here.
2. The operation itself is a `file` Action carrying those facts (hc.cu.files_step): the gate decides it from
   the policy table (trash, an overwrite and a runnable open ask with a card naming the count and the folder;
   the rest just run), then the ticketed `input`; the client re-checks confinement and the judged facts at
   post time (`stale` when they changed) and its stopped latch before the effect.
3. The answer: a listing (names, kinds, sizes, dates) fenced as file data; for every change, the undo record
   the client reported (from -> to) is kept on the session as one `Change` (newest UNDO_MAX) so a later
   "undo that" (`files undo`, hc.cu.files_undo) can take it back through this same path. A zip is stat'ed
   right after it is made, so its undo trashes it only while it is still that same file.
"""

from collections.abc import Callable
from typing import Any

from hc.core.printable import safe_text
from hc.cu import files_step
from hc.cu.actions import CuAction
from hc.cu.files import FileReq
from hc.cu.files_change import Change
from hc.observe.fence import fence
from hc.providers.computer_use import CuResult
from hc.wire.cu import FileFacts, FileOutcome, FileStatItem

NEEDS_STAT = frozenset({"trash", "move", "rename", "open"})
REASONS = {  # the client's file refusals (hc.cu.calls folds them into its reason texts)
    "off_limits": ("Not allowed: the files tool works only inside the user's home folder, never on hidden "
                   "files, ~/Library or handcuffs' own files. Tell the user."),
    "not_found": "Error: nothing is at that path. List the folder to see what is there.",
    "exists": "Error: an item with that name is already there; choose another name.",
}  # fmt: skip
NOT_CHECKED = "Error: the files couldn't be checked; nothing was done."
REHEARSED = "Planned only (rehearsal): nothing was done."
NAME_MAX = 120
UNDO_MAX = 200  # the newest file changes kept for an undo


def _err(cu: CuAction, toolset: str | None, text: str) -> CuResult:
    return CuResult(cu.tool_id, toolset, text=text, is_error=True)


async def _step(runner: Any, cu: CuAction, toolset: str | None, shot_id: str, op: str,
                facts: FileFacts, req: FileReq) -> FileOutcome | CuResult | None:  # fmt: skip
    """One gated, ticketed `files` input; its outcome, the halting result, or None (rehearsal)."""
    action, view = files_step.build(
        req, op, facts, shot_id=shot_id, agent=runner.session.agent, app=runner._front(),
        turn=runner.turn, line_no=runner._line())  # fmt: skip
    halted = await runner.submit_step(cu, toolset, action, view)
    if halted is not None:
        return halted  # type: ignore[no-any-return]
    sent = runner.last_sent
    if sent is None:
        return None
    outcome: FileOutcome | None = sent.files
    return outcome if outcome is not None else FileOutcome(facts=None, items=None, more=None, undo=None)


async def run(runner: Any, cu: CuAction, toolset: str | None, shot_id: str) -> CuResult:
    req = cu.files
    assert req is not None
    if req.op == "undo":
        from hc.cu import files_undo  # it runs its steps through `run_req`

        return await files_undo.run(runner, cu, toolset, shot_id)
    return await run_req(runner, cu, toolset, shot_id, req)


async def stat_of(runner: Any, cu: CuAction, toolset: str | None, shot_id: str,
                  req: FileReq) -> FileFacts | CuResult | None:  # fmt: skip
    """The read-only stat of `req`'s paths for its operation (or the halting result; None in rehearsal)."""
    checked = await _step(runner, cu, toolset, shot_id, "stat", files_step.NO_FACTS, req)
    if checked is None or isinstance(checked, CuResult):
        return checked
    got = checked.facts
    if got is None or got.count != len(req.paths) or len(got.items) != len(req.paths):
        return _err(cu, toolset, NOT_CHECKED)
    return got


async def run_req(runner: Any, cu: CuAction, toolset: str | None, shot_id: str, req: FileReq, *,
                  record: bool = True, check: Callable[[FileFacts], str | None] | None = None,
                  items: list[FileStatItem] | None = None) -> CuResult:  # fmt: skip
    """One file operation (stat first when it needs facts); `record`: keep its undo on the session.
    fix-actions: `check` reads the bound stat's facts and returns a refusal text to stop before the change
    (an undo's identity check); `items` are the judged items of an operation with no stat (`put_back`: the
    trashed item's dev:inode, which the client re-checks)."""
    facts = FileFacts(count=len(req.paths), folder=None, overwrite=False, runnable=False, items=items or [])
    if req.op in NEEDS_STAT:
        checked = await stat_of(runner, cu, toolset, shot_id, req)
        if isinstance(checked, CuResult):
            return checked
        if checked is None:
            return CuResult(cu.tool_id, toolset, text=REHEARSED)
        facts = checked
        refused = check(facts) if check is not None else None
        if refused is not None:
            return _err(cu, toolset, refused)
    got = await _step(runner, cu, toolset, shot_id, req.op, facts, req)
    if isinstance(got, CuResult):
        return got
    if got is None:
        return CuResult(cu.tool_id, toolset, text=REHEARSED)
    moves = tuple((move.src, move.dst) for move in got.undo or ())
    if record and moves:  # the session's, so a later task's "undo that" can take it back
        made = await _made_id(runner, cu, toolset, shot_id, req.op, moves)
        known = {i.path: i for i in facts.items}  # the stat's items: each moved item's dev:inode
        undo = runner.session.file_undo
        undo.append(Change(req.op, moves, made, tuple(known.get(src or "") for src, _ in moves)))
        del undo[:-UNDO_MAX]
    return CuResult(cu.tool_id, toolset, text=answer(req.op, got, facts, runner.session.tag))


async def _made_id(runner: Any, cu: CuAction, toolset: str | None, shot_id: str, op: str,
                   moves: tuple[tuple[str | None, str | None], ...]) -> str | None:  # fmt: skip
    """A new zip's dev:inode right after it was made (its undo trashes only that same file), else None."""
    if op != "zip" or len(moves) != 1 or moves[0][0] is not None or moves[0][1] is None:
        return None
    got = await stat_of(runner, cu, toolset, shot_id, FileReq("trash", (moves[0][1],)))
    return got.items[0].id if isinstance(got, FileFacts) and got.items else None


def _size(n: int | None) -> str:
    if n is None:
        return ""
    for unit, scale in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if n >= scale:
            return f", {n / scale:.1f} {unit}"
    return f", {n} bytes"


def answer(op: str, got: FileOutcome, facts: FileFacts, tag: str) -> str:
    """The model's text for a done step; any file name the client reported is fenced as file data."""
    if op == "list":
        lines = []
        for item in got.items or ():
            pairs = (("added", item.added), ("modified", item.modified))
            dates = "".join(f", {k} {v.replace('T', ' ')}" for k, v in pairs if v)
            lines.append(f"{safe_text(item.name, NAME_MAX)} ({item.kind}{_size(item.bytes)}{dates})")
        if got.more:
            lines.append(f"(+{got.more} more, older)")
        body = "\n".join(lines) or "(empty folder)"
        return "Items, newest first:\n" + fence("file", body, tag=tag)
    if op == "trash":
        return f"Moved {facts.count} item{'s' if facts.count != 1 else ''} to the Trash (it can be put back)."
    made = [m.dst for m in got.undo or () if m.src is None and m.dst]
    if made:
        return "done; created:\n" + fence("file", "\n".join(safe_text(p, 300) for p in made), tag=tag)
    return "done"
