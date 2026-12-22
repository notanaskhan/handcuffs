"""Closing a tab or window (F195, launch.md L37, ADR 0055): what the classifier calls the close class.

Closing just runs (a note, never a card); quitting an app keeps its one tap. This module only says whether a
key combo or a pressed control is a close. `hc.safety.intent` asks it after its one-tap stems (spend, delete,
send, quit) found nothing, so a close whose words also say delete, discard, don't save, send, pay or quit
keeps that class.

- Keys: main key `w` with exactly `cmd`, `cmd+shift` or `cmd+alt`. Every other `cmd`+`w` set stays quit.
- A pressed control: its name (the picked item for a pick, else the label), normalised, with leading and
  trailing punctuation dropped, is exactly one of CLOSE_NAMES. Exact, so a page can't widen it with words
  ("Close account", "Close without saving" are not closes; intent keeps them one tap).
- A window's close button: an AXButton with subrole AXCloseButton, `in_web` exactly False (a web page can't
  report it; unknown fails closed), whose label is blank or one of CLOSE_NAMES.

Pure; never raises on resolver data (intent validates TargetInfo first). Reasons carry our own words only.
"""

import re
from typing import Any

from hc.core.match import FIELD_CAP, normalise

CLOSE_MODS = frozenset({frozenset({"cmd"}), frozenset({"cmd", "shift"}), frozenset({"cmd", "alt"})})
CLOSE_NAMES = frozenset({
    "close", "close tab", "close window", "close all", "close all tabs", "close all windows",
    "close other tabs", "close other windows", "close tabs to the right", "close tabs to the left",
    "close this tab", "close this window", "close button",
})  # fmt: skip
CLOSE_BUTTON_SUBROLE = "AXCloseButton"
SUBROLE_REASON = "subrole:close"
_EDGES = re.compile(r"^[^a-z0-9]+|[^a-z0-9]+$")


def close_combo(mods: frozenset[str], key: str) -> bool:
    """cmd+w, cmd+shift+w, cmd+alt+w (mods without the main key)."""
    return key == "w" and mods in CLOSE_MODS


def _name(text: str | None) -> str:
    if not text:
        return ""
    return " ".join(_EDGES.sub("", normalise(text[:FIELD_CAP])).split())


def close_press(target: Any, item: str) -> str | None:
    """The close reason for pressing `target` (a validated TargetInfo), or None when it isn't a close."""
    name = _name(item) if item else _name(target.label)
    if name in CLOSE_NAMES:
        return f"keyword:close:{name.replace(' ', '_')}"
    if (
        not item
        and target.role == "AXButton"
        and target.subrole == CLOSE_BUTTON_SUBROLE
        and target.in_web is False
        and not name
    ):
        return SUBROLE_REASON
    return None


__all__ = ["CLOSE_MODS", "CLOSE_NAMES", "SUBROLE_REASON", "close_combo", "close_press"]
