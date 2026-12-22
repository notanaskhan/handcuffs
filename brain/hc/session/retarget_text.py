"""F193's fixed lines and planner notes (docs/sprints/F193.md D1, D3.6, D4a, D5, D8).

The planner sees only the three NOTE builders (`now_in`, `already_in`, `did_not_open`): the one resolved app's
scrubbed name (escaped, capped at NAME_MAX) and pattern-checked bundle ids, never another catalog entry. Every
bundle id is checked against BUNDLE before it is put into any note, line or span (`bundle_ok`); a failing id
never reaches one (the caller ends the run with BAD_BUNDLE, which names nothing). The user-facing lines go to
stdout only, never to a model."""

import re

from hc.core.printable import safe_text

NAME_MAX = 64
BUNDLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,254}")  # the timing log's bundle-id rule (hc.telemetry)
BAD_BUNDLE = "hc: the app the launch opened could not be checked; the task stopped here."


def bundle_ok(bundle_id: object) -> bool:
    return isinstance(bundle_id, str) and BUNDLE.fullmatch(bundle_id) is not None


def _name(name: str | None, bundle_id: str) -> str:
    return safe_text(name, NAME_MAX) if name else bundle_id


def now_in(name: str | None, bundle_id: str) -> str:
    return f"now in {_name(name, bundle_id)} ({bundle_id})"


def already_in(name: str | None, bundle_id: str) -> str:
    return f"already in {_name(name, bundle_id)} ({bundle_id})"


LAUNCH_FAILED_NOTE = "Do not launch it again: reach it another way, or write fail."  # chrome-task


def did_not_open(bundle_id: str, status: str, reason: str | None, current: str) -> str:
    """D5 (Rev 1 M7): the two bundle ids and closed enums only; the current app's name is not repeated.
    chrome-task: plus the fixed LAUNCH_FAILED_NOTE (the same launch is never planned again in this task)."""
    why = status if reason is None else f"{status}: {reason}"
    return f"{bundle_id} did not open ({why}); still in {current}. {LAUNCH_FAILED_NOTE}"


def couldnt_open_line(tag: str, name: str | None, bundle_id: str) -> str:
    """chrome-task: the task's end when the planner launches an app that already failed to open."""
    shown = safe_text(name, NAME_MAX) if name else safe_text(bundle_id, NAME_MAX)
    return f"{tag} could not: couldn't open {shown}."


def didnt_open_line(tag: str, name: str | None, bundle_id: str, current: str) -> str:
    return f"{tag} {_name(name, bundle_id)} didn't open; still in {safe_text(current, NAME_MAX)}"


def rehearsal_not_running(tag: str, name: str | None, bundle_id: str) -> str:
    shown = _name(name, bundle_id)
    return f"{tag} would open {shown}; Rehearsal stops here because {shown} isn't open"


def rehearsal_needs_ok(tag: str, name: str | None, bundle_id: str) -> str:
    return f"{tag} Rehearsal stops here: opening {_name(name, bundle_id)} needs your OK"


def switching_paused(tag: str) -> str:
    return f"{tag} paused: switching between the same apps without doing anything else; tell me how to go on"
