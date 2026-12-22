"""Refusals from the fresh observe right before an act step: after a wait (F179 (c), ADR 0031) the app may
have changed while the user looked at a card; and every act step in armed Live (F050/F051, ADR 0038).

`deny.focus_moved`: the fresh observation after the wait shows another focused element, or the target's
fingerprint is gone or no longer unique. `deny.recheck_failed`: the fresh observation could not be had or
trusted (timeout, lost client, not reachable, another process, not newer, no observer wired). Both are
refusals, never confirms; the session then ends the turn and re-plans from a fresh look.
"""

from typing import Final

FOCUS_MOVED: Final = "deny.focus_moved"
RECHECK_FAILED: Final = "deny.recheck_failed"
# F050/F051 (ADR 0038): the per-step observe right before an act. `deny.stale_target`: the judged target's
# fingerprint is gone (a complete walk) or not unique, so the run re-plans from a fresh look.
# `deny.unreachable`: the app isn't reachable right now; the run ends with the reach line (exit 4).
STALE_TARGET: Final = "deny.stale_target"
UNREACHABLE: Final = "deny.unreachable"
# F053 (ADR 0037, contract Rev 3 E12): after a toggle-on card, the re-observe shows the app already on screen
# (same bundle, same pid): no bring-forward is needed, nothing is sent; the turn goes on with a fresh look.
FOCUS_NOT_NEEDED: Final = "focus_change.not_needed"
# interact: `put focus "<text>"` found no single, known, editable, non-secure focused element in a fresh look
# (hc.session.focus_put). Nothing is typed; the run re-plans from a fresh look.
NO_FOCUS: Final = "deny.no_focus"
