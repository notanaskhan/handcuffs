"""The brain's mirror of the client's stop tap (F035, spec S-7, ADR 0020).

The client decides tap health and reports it with what v1 already has: `stop_tap` in `hello.capabilities` when
the tap was ok as the hello was built, and `tap` (ok / unhealthy / absent) in every client heartbeat. A `null`
tap counts as unhealthy. A heartbeat is newer than the hello.

- `refusal()` is what F036 calls before it sends `arm`: None only while the tap is ok, otherwise a fixed text
  naming Input Monitoring and Accessibility. Nothing from the client is echoed or logged.
- While Live (`live()`), any state other than ok stops the run: `StopSwitch.stop("permission_lost")`,
  synchronously, the first time only (the switch ignores repeats). In Rehearsal tap health is only recorded:
  Rehearsal posts nothing, so it works without a tap. Until F036 the run's `live` is always False.
"""

from collections.abc import Callable, Iterable
from typing import Final

from hc.session.stop import StopSwitch

STOP_TAP: Final = "stop_tap"
NO_TAP: Final = (
    "hc: Live needs the stop gesture (Esc twice), but handcuffs can't watch the keyboard. Allow the app that "
    "runs hc in System Settings > Privacy & Security > Input Monitoring and Accessibility, then quit and "
    "reopen that app and start a new session. Rehearsing instead."
)
TAP_UNHEALTHY: Final = (
    "hc: Live needs the stop gesture (Esc twice), but it isn't working right now: another app may have "
    "secure keyboard entry on (a password field or Terminal's Secure Keyboard Entry), or macOS turned the "
    "keyboard watch off. Turn secure entry off or start a new session; if it keeps happening, check Input "
    "Monitoring and Accessibility in System Settings > Privacy & Security. Rehearsing instead."
)
_STATES: Final = frozenset({"ok", "unhealthy", "absent"})


class TapWatch:
    def __init__(self, switch: StopSwitch, *, live: Callable[[], bool],
                 on_change: Callable[[], None] | None = None) -> None:  # fmt: skip
        """`on_change` (F120, app trees): called on the event loop from `hello`/`beat` only when the state
        changed, after `check()` (a stop comes first). It must not block or await."""
        self._switch, self._live, self._on_change = switch, live, on_change
        self._state = "absent"
        self.beats = 0  # heartbeats seen (tests wait on it)

    @property
    def state(self) -> str:
        return self._state

    def hello(self, capabilities: Iterable[str]) -> None:
        """The hello's capabilities, unless a heartbeat already said something newer."""
        before = self._state
        if self.beats == 0:
            self._state = "ok" if STOP_TAP in frozenset(capabilities) else "absent"
        self.check()
        self._changed(before)

    def beat(self, tap: str | None) -> None:
        """One client heartbeat's `tap`."""
        self.beats += 1
        before = self._state
        self._state = tap if tap in _STATES else "unhealthy"
        self.check()
        self._changed(before)

    def _changed(self, before: str) -> None:
        if self._on_change is not None and self._state != before:
            self._on_change()

    def check(self) -> None:
        """While Live, a tap that isn't ok stops everything (synchronous; never awaits)."""
        if self._state != "ok" and not self._switch.stopped and self._live():
            self._switch.stop("permission_lost")

    def refusal(self) -> str | None:
        if self._state == "ok":
            return None
        return NO_TAP if self._state == "absent" else TAP_UNHEALTHY
