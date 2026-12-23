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
   the client reported (from -> to) is kept on the session (newest UNDO_MAX) so a later "undo that" can put
   it back (the undo itself is not built yet).
"""

from typing import Any

from hc.core.printable import safe_text
from hc.cu import files_step
from hc.cu.actions import CuAction
from hc.observe.fence import fence
from hc.providers.computer_use import CuResult
from hc.wire.cu import FileFacts, FileOutcome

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
                facts: FileFacts) -> FileOutcome | CuResult | None:  # fmt: skip
    """One gated, ticketed `files` input; its outcome, the halting result, or None (rehearsal)."""
    assert cu.files is not None
    action, view = files_step.build(
        cu.files, op, facts, shot_id=shot_id, agent=runner.session.agent, app=runner._front(),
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
    facts = FileFacts(count=len(req.paths), folder=None, overwrite=False, runnable=False, items=[])
    if req.op in NEEDS_STAT:
        checked = await _step(runner, cu, toolset, shot_id, "stat", files_step.NO_FACTS)
        if isinstance(checked, CuResult):
            return checked
        if checked is None:
            return CuResult(cu.tool_id, toolset, text=REHEARSED)
        got_facts = checked.facts
        if got_facts is None or got_facts.count != len(req.paths) or len(got_facts.items) != len(req.paths):
            return _err(cu, toolset, NOT_CHECKED)
        facts = got_facts
    got = await _step(runner, cu, toolset, shot_id, req.op, facts)
    if isinstance(got, CuResult):
        return got
    if got is None:
        return CuResult(cu.tool_id, toolset, text=REHEARSED)
    undo = runner.session.file_undo  # the session's, so a later task's "undo that" can put it back
    undo.extend((move.src, move.dst) for move in got.undo or ())
    del undo[:-UNDO_MAX]
    return CuResult(cu.tool_id, toolset, text=answer(req.op, got, facts, runner.session.tag))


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
