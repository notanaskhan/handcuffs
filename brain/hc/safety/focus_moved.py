"""Refusals after a wait (F179 (c), ADR 0031): the app may have changed while the user looked at a card.

`deny.focus_moved`: the fresh observation after the wait shows another focused element, or the target's
fingerprint is gone or no longer unique. `deny.recheck_failed`: the fresh observation could not be had or
trusted (timeout, lost client, not reachable, another process, not newer, no observer wired). Both are
refusals, never confirms; the session then ends the turn and re-plans from a fresh look.
"""

from typing import Final

FOCUS_MOVED: Final = "deny.focus_moved"
RECHECK_FAILED: Final = "deny.recheck_failed"
