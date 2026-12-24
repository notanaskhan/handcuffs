"""Phase A (docs/realtime-architecture.md § 4.4 "every step waits on a model"; ADR 0081 item 7): a batch of
deterministic actions that all succeeded needs no "is it done?" turn.

Each posted step is one of:
- `det`: opening a URL or an app, a media key, arranging a window, switching a Space, a `files` change or open
  (not `list`, whose answer the model must read);
- `search`: a plain Return into a field whose AX structure says it searches (hc.safety.search_return: a search
  field, a pinned address bar, a search landmark, an autocompleting web combo box, a toolbar field) or one the
  decisions model judged a search (`note:return.model_search`);
- `prep`: typing, pasting or a no-Return key chord (cmd+l, cmd+t), which counts only when a `search`
  follows it in the same batch ("type the query, then Return");
- `other`: everything else (clicks, scrolls, a Return that may send, screenshots, zooms, waits).

`ends(kinds)` is True when the batch was all `det` / `file` / `search` / `prep`, it held a `search` or a
`file`
step (security pass: a launch or open_url with narration alone still gets its look unless the model called
task_done), and every `prep` was followed by a `search`. The loop (hc.cu.loop) then ends the task with the
model's own sentence
when it gave one, no follow-up is queued and the user didn't ask a question (the answer needs a look).
Nothing here is an app, a site or a coordinate: it reads the member name and the focused element's
structure only.
"""

from collections.abc import Iterable
from typing import Final

from hc.safety.intent import TargetInfo
from hc.safety.search_return import OMNIBOX_RETURN, SEARCH_KINDS, search_kind

DET: Final = "det"
FILE: Final = "file"
SEARCH: Final = "search"
PREP: Final = "prep"
OTHER: Final = "other"
MEMBERS: Final = frozenset({"open_url", "launch", "media", "window", "space_left", "space_right"})
PREP_MEMBERS: Final = frozenset({"type", "paste", "key"})
MODEL_SEARCH: Final = "note:return.model_search"
FILE_READS: Final = frozenset({"list"})


def kind(member: str, combo: str | None, focus: TargetInfo | None, bundle_id: str,
         reasons: Iterable[str] = ()) -> str:  # fmt: skip
    """The kind of one posted step (see the module docstring). Unknown or doubtful: `other`."""
    if member in MEMBERS:
        return DET
    if member == "key" and combo == "return":
        if MODEL_SEARCH in reasons:
            return SEARCH
        found = search_kind("return", focus, focus is not None, bundle_id)
        return SEARCH if found in SEARCH_KINDS or found == OMNIBOX_RETURN else OTHER
    if member in PREP_MEMBERS and (combo is None or "return" not in combo.split("+")):
        return PREP
    return OTHER


def file_kind(op: str) -> str:
    return OTHER if op in FILE_READS else FILE


def ends(kinds: Iterable[str]) -> bool:
    seen = list(kinds)
    if not seen or any(k not in (DET, FILE, SEARCH, PREP) for k in seen):
        return False
    if SEARCH not in seen and FILE not in seen:
        return False  # security pass MEDIUM: a launch or open_url plus narration still gets its look
    if all(k == PREP for k in seen):
        return False
    waiting = False
    for k in seen:
        if k == PREP:
            waiting = True
        elif k == SEARCH:
            waiting = False
        elif waiting:
            return False  # a typed text then something other than its search Return
    return not waiting


__all__ = ["DET", "FILE", "OTHER", "PREP", "SEARCH", "ends", "file_kind", "kind"]
