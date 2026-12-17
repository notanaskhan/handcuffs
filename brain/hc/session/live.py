"""The brain's one Live flag for a run (F036, ADR 0030).

`LiveState` starts unarmed (Rehearsal, the default). Only `hc.session.live_arm.arm_live` calls `begin`, and
only with the exchange's `ArmOutcome`: it arms iff the outcome is exactly `ArmOutcome(True, None)` and the
stop switch is still clear. `end()` clears it for good: one Live period per run, mirroring the client's one
per process.
F049: `arm_id()` is the id of the `arm` the client accepted; every ticket binds it (ADR 0033), so a ticket
from another Live period is refused by the client. Set only in `begin`, together with `_on`.
The instance is callable (`live()`), the reader TapWatch, the Session and the Dispatcher share.
Guardrail (tests/guardrails/live_path.py): `_on = True` is written only in `begin`.
"""

import re
from collections.abc import Callable

from hc.session.arming import ArmOutcome

_ARM_ID = re.compile(r"msg_[A-Za-z0-9_-]{8,64}")


class LiveState:
    def __init__(self) -> None:
        self._on = False
        self._ended = False
        self._arm_id: str | None = None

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
        if type(outcome.arm_id) is not str or not _ARM_ID.fullmatch(outcome.arm_id):
            return False
        try:
            if stopped() is not False:
                return False
        except Exception:
            return False  # fail closed
        self._arm_id = outcome.arm_id
        self._on = True
        return True

    def arm_id(self) -> str | None:
        """The armed period's arm id; None when not Live (no ticket is minted then)."""
        return self._arm_id if self._on else None

    def end(self) -> bool:
        """Disarm for good (idempotent, never raises). True iff it was armed: the caller owes a `disarm`."""
        was = self._on
        self._on = False
        self._ended = True
        return was
