"""fix-actions: one recorded file change, for "undo that" (hc.cu.files_undo). Kept on the session
(`Session.file_undo`, newest last, at most files_run.UNDO_MAX), never logged or printed (the paths are the
user's data)."""

from dataclasses import dataclass, field

from hc.wire.cu import FileStatItem

Move = tuple[str | None, str | None]


@dataclass(frozen=True, slots=True)
class Change:
    """`op`: the change (rename, move, trash, new_folder, zip, screenshot). `moves`: the client's undo
    records, in the order they happened (src -> dst; src None: created; a trash's dst is its place in the
    Trash; an approved overwrite's old item comes first, moved to the Trash). `made`: a new zip's dev:inode
    right after it was made (a stat), so its undo trashes only that same file. `items`: per move, the moved
    item as the stat before the change named it (its dev:inode; None when there was no stat of it, as for an
    overwrite's replaced item): an undo only moves back that same item (security review)."""

    op: str
    moves: tuple[Move, ...]
    made: str | None = field(default=None)
    items: tuple[FileStatItem | None, ...] = field(default=())
