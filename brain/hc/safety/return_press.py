"""Return on a focused link (human 2026-12-23: Return on an ordinary button or link should just run).

A plain Return with a link focused follows that link, so the gate judges it exactly like a click on the
link (intent._keys hands it to the classifier's own press path): an ordinary link just runs; a link that is
a send / spend / grant / delete control gets that control's outcome; a secure focus is the credential class.
Buttons keep the send rule: on a native button Return presses the window's default button, not the focused one
(macOS), so the agent clicks buttons instead.
"""

import dataclasses
from collections.abc import Callable
from typing import Any

from hc.core.action import Verb


def as_click(focused: Any, ok: bool, press: Callable[[Verb, str, Any, bool], Any]) -> Any | None:
    """A Return on a focused link, classified as a tap on it (with `keys:return-press`); else None."""
    if not ok or focused is None or getattr(focused, "role", None) != "AXLink":
        return None
    judged = press(Verb.TAP, "", focused, True)
    return dataclasses.replace(judged, reasons=(*judged.reasons, "keys:return-press"))
