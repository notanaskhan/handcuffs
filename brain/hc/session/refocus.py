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
- `recheck()` asks the injected observer for one fresh observation (the run builds it from
  `fetch_observation`, so `act.observe.build_observe` stays the only observe builder) and returns None when
  it shows the same thing, else the refusal's rule id. Same thing means: reach ok, the same bundle and
  process, a newer gen, exactly the judged focused fingerprint (None against a value, or several focused
  rows, is a change), and the judged target fingerprint exactly once (never matched by ref; F025 twin rule).
  A pass keeps the judged gen and fingerprints: the act's ticket still names them, and the client
  re-verifies by fingerprint in its own walk.

Rehearsal and an unarmed Live never re-check: nothing there can become a ticket.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from hc.core.action import Action
from hc.core.clock import Clock
from hc.core.ids import ActionId
from hc.core.spans import SpanRecorder
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED
from hc.session.observe_once import record_span
from hc.session.resolver import ShownResolver
from hc.wire.observe import ObservationBody

RECHECK_CODES: dict[str | None, str] = {None: "ok", FOCUS_MOVED: "stale", RECHECK_FAILED: "error"}

Reobserve = Callable[[], Awaitable[ObservationBody | None]]
MAX_REMEMBERED = 64


@dataclass(frozen=True, slots=True)
class Judged:
    gen: int | None
    target_fp: str | None
    focused_fp: str | None


class WaitBarrier:
    def __init__(self) -> None:
        self.waited = False
        self.reobserve: Reobserve | None = None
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

    async def recheck(
        self, judged: Judged | None, action: Action, *, bundle: str, pid: int | None, clock: Clock,
        timing: SpanRecorder | None,
    ) -> str | None:  # fmt: skip
        start = clock.monotonic_ns()
        verdict = await self._verdict(judged, action, bundle=bundle, pid=pid)
        ms = (clock.monotonic_ns() - start) / 1e6
        # F183 fix: span names and outcome codes are closed sets (telemetry.timing); a rule id is no outcome.
        record_span(timing, "recheck", ms, app=bundle, outcome=RECHECK_CODES.get(verdict, "error"),
                    agent=action.agent)  # fmt: skip
        if verdict is None:
            self.waited = False
        return verdict

    async def _verdict(
        self, judged: Judged | None, action: Action, *, bundle: str, pid: int | None
    ) -> str | None:
        if judged is None or judged.gen is None or self.reobserve is None or pid is None:
            return RECHECK_FAILED
        try:
            body = await self.reobserve()
        except Exception:
            return RECHECK_FAILED
        if type(body) is not ObservationBody or body.reach != "ok":
            return RECHECK_FAILED
        if body.app.bundle_id != bundle or body.app.pid != pid or body.gen <= judged.gen:
            return RECHECK_FAILED
        focused = [e.fingerprint for e in body.elements if "focused" in e.flags]
        now_focused = focused[0] if len(focused) == 1 else None
        if len(focused) > 1 or now_focused != judged.focused_fp:
            return FOCUS_MOVED
        if action.target is not None:
            if judged.target_fp is None:
                return FOCUS_MOVED
            if sum(e.fingerprint == judged.target_fp for e in body.elements) != 1:
                return FOCUS_MOVED
        return None
