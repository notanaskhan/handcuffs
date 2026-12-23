"""file-tools (ADR 0079): one `files` operation as the gate's `file` Action, its `CuStep` and its view.

The Action's app is the front app (the context the user asked from: a password manager, System Settings or
handcuffs in front still denies, docs/policy.md); its args are always the full fixed set (hc.safety.cu_body
FILE_ACTION_KEYS): the operation, the paths (one per line), the destination, the new name, the window, and
the facts the read-only stat step reported (count, folder, overwrite, runnable), plus the card's summary
("Move 12 items from Downloads to the Trash?"), built here from those facts only. The decision's digest binds
them all; the wire body's `files` args are rebuilt from them (cu_body.file_args) and the client re-checks
the judged facts at post time.
"""

from dataclasses import dataclass
from typing import Any

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.cu.files import FileReq
from hc.safety.cu_body import CuStep, file_args
from hc.wire.cu import FileFacts

NO_FACTS = FileFacts(count=0, folder=None, overwrite=False, runnable=False)
FOLDER_MAX = 60


def _items(n: int) -> str:
    return "1 item" if n == 1 else f"{n} items"


def _last(path: str | None) -> str:
    if not path:
        return "your home folder"
    name = path.rstrip("/").rsplit("/", 1)[-1]
    return "your home folder" if name in ("", "~") else name[:FOLDER_MAX]


def _parent(path: str) -> str:
    trimmed = path.rstrip("/")
    return trimmed.rsplit("/", 1)[0] if "/" in trimmed else "~"


OTHER = {"list": "List {}", "reveal": "Show {} in Finder", "new_folder": "Make the folder {}",
         "zip": "Zip {}",
         "screenshot": "Save a screenshot to {}", "stat": "Check {}"}  # fmt: skip


def summary(req: FileReq, facts: FileFacts) -> str:
    """The card's one sentence (shown escaped, in the untrusted block: folder and file names are data)."""
    folder = (facts.folder or _last(_parent(req.paths[0])))[:FOLDER_MAX]
    n = facts.count
    if req.op == "trash":
        return f"Move {_items(n)} from {folder} to the Trash?"
    if req.op == "move":
        tail = ", replacing the item with the same name there?" if facts.overwrite else "?"
        return f"Move {_items(max(n, 1))} from {folder} to {_last(req.dest)}{tail}"
    if req.op == "rename":
        tail = ", replacing the item that already has that name?" if facts.overwrite else "?"
        return f"Rename {_items(max(n, 1))} in {folder}{tail}"
    if req.op == "open":
        kind = " It is an app, installer, disk image or script." if facts.runnable else ""
        return f"Open {_last(req.paths[0])}?{kind}"
    return OTHER.get(req.op, "Work with {}").format(_last(req.paths[0]))


def args_of(req: FileReq, op: str, facts: FileFacts) -> dict[str, str | int]:
    return {"cu": "files", "op": op, "paths": "\n".join(req.paths), "dest": req.dest or "",
            "name": req.name or "", "window": req.window or "", "count": facts.count,
            "folder": (facts.folder or "")[:80], "overwrite": int(facts.overwrite),
            "runnable": int(facts.runnable), "summary": summary(req, facts)}  # fmt: skip


@dataclass(frozen=True, slots=True)
class FileView:
    """The gate's resolver for a `files` step: no element (nothing on screen is touched), the member named
    `files.<op>` for the policy table, never a dialog. Immutable."""

    cu_step: CuStep
    op: str

    def policy_facts(self) -> dict[str, object]:
        return {"member": f"files.{self.op}"}

    def grant_view(self) -> bool:
        return False

    def resolve(self, ref: str) -> None:
        return None

    def focused(self) -> None:
        return None

    def table_gen(self) -> int:
        return 0

    def fingerprint(self, ref: str) -> None:
        return None

    def focused_fingerprint(self) -> None:
        return None


def build(req: FileReq, op: str, facts: FileFacts, *, shot_id: str, agent: AgentRef, app: AppRef,
          turn: TurnId, line_no: int) -> tuple[Action, FileView]:  # fmt: skip
    """`op` is the request's operation, or `stat` (the read-only check before a gated change)."""
    action = Action(id=ActionId.new(), agent=agent, app=app, verb=Verb.FILE, args=args_of(req, op, facts),
                    turn=turn, line_no=line_no)  # fmt: skip
    files: Any = file_args(action)
    step = CuStep(shot_id=shot_id, member="files", args={
        "point": None, "to": None, "text": None, "direction": None, "amount": None, "repeat": None,
        "duration_ms": None, "mods": None, "files": files})  # fmt: skip
    return action, FileView(step, op)
