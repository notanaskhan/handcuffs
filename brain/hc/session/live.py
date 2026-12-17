"""The brain's one Live flag for a run (F036, ADR 0030).

`LiveState` starts unarmed (Rehearsal, the default). Only `hc.session.live_arm.arm_live` calls `begin`, and
only with the exchange's `ArmOutcome`: it arms iff the outcome is exactly `ArmOutcome(True, None)` and the
stop switch is still clear. `end()` clears it for good: one Live period per run, mirroring the client's one
per process.
The instance is callable (`live()`), the reader TapWatch, the Session and the Dispatcher share.
Guardrail (tests/guardrails/live_path.py): `_on = True` is written only in `begin`.
"""

from collections.abc import Callable

from hc.session.arming import ArmOutcome


class LiveState:
    def __init__(self) -> None:
        self._on = False
        self._ended = False

    @property
    def armed(self) -> bool:
        return self._on

    def __call__(self) -> bool:
        return self._on

    def begin(self, outcome: ArmOutcome, *, stopped: Callable[[], bool]) -> bool:
        """Arm from the exchange's answer. False (and unarmed) for anything but a clean armed outcome, a
        stop, or a run that was already Live once."""
        if self._on or self._ended or type(outcome) is not ArmOutcome:
            return False
        if outcome.armed is not True or outcome.reason is not None:
            return False
        try:
            if stopped() is not False:
                return False
        except Exception:
            return False  # fail closed
        self._on = True
        return True

    def end(self) -> bool:
        """Disarm for good (idempotent, never raises). True iff it was armed: the caller owes a `disarm`."""
        was = self._on
        self._on = False
        self._ended = True
        return was
