"""The wait barrier (F179 (c), ADR 0031; F030 security re-check; spec B-8).

Any wait for the user lets the app change underneath: a confirm card (Yes, No, timeout, cancel, error), a
heads-up (Now or expiry) or an `ask` and its answer. After one, the session's view of focus and targets is
stale, so the next app-touching action in armed Live re-observes **before** anything is decided or ticketed:

- `mark()` sets the barrier. The session calls it for every `ask` and `wait` it submits and on every
  `submit_confirmed`; `ConfirmQueue.confirm(..., waited=)` calls it on every resolution. `reset()` clears it
  (a new turn with a fresh observation, the turn's end, a stop).
- `snapshot()` records what the gate judges against: the table gen, the target's fingerprint and the focused
  element's fingerprint. A decision held for a confirm keeps its snapshot (`remember`, at most 64 per turn)
  until `submit_confirmed` takes it (`take`).
- The re-check itself is the step check's (hc.session.step_check, F050/F051): one fresh observation, the
  same comparison as every armed act step, plus the focus rule while the barrier is set. A pass clears it.

Rehearsal and an unarmed Live never re-check: nothing there can become a ticket.
"""

from dataclasses import dataclass

from hc.core.action import Action
from hc.core.ids import ActionId
from hc.safety.focus_moved import FOCUS_MOVED, FOCUS_NOT_NEEDED, RECHECK_FAILED
from hc.session.resolver import ShownResolver

RECHECK_CODES: dict[str | None, str] = {
    None: "ok",
    FOCUS_MOVED: "stale",
    RECHECK_FAILED: "error",
    FOCUS_NOT_NEEDED: "fresh",
}  # F053: on screen after the card

MAX_REMEMBERED = 64


@dataclass(frozen=True, slots=True)
class Judged:
    gen: int | None
    target_fp: str | None
    focused_fp: str | None


class WaitBarrier:
    def __init__(self) -> None:
        self.waited = False
        self._held: dict[ActionId, Judged] = {}

    def mark(self) -> None:
        self.waited = True

    def reset(self) -> None:
        self.waited = False
        self._held.clear()

    def snapshot(self, action: Action, resolver: ShownResolver) -> Judged:
        """What the gate judges against; anything unreadable is None (a later re-check then refuses)."""
        try:
            gen = resolver.table_gen() if resolver.knows_any() else None
        except LookupError:
            gen = None
        target = None
        if action.target is not None and resolver.knows(action.target):
            try:
                target = resolver.fingerprint(action.target)
            except LookupError:
                target = None
        return Judged(gen, target, resolver.focused_fingerprint())

    def remember(self, action: Action, judged: Judged) -> None:
        if len(self._held) >= MAX_REMEMBERED:
            self._held.pop(next(iter(self._held)))
        self._held[action.id] = judged

    def take(self, action: Action) -> Judged | None:
        return self._held.pop(action.id, None)
