"""The Live half of one app tree (F120, contract § 0.1-0.2; ADR 0057).

A tree is Live-capable only when the app spawned it so (its spawn marker `session_cmd.LIVE_ENV`, read by
`take_live` into `SessionConfig.live_capable`); nothing on the app channel reaches this module (guardrails
G-L1/G-L2). A Live-capable tree arms once, after the client's hello, through F036's own path
(`LiveRun.install` first, then `arm_live`: TapWatch refusal, `ArmExchange`, stop re-check, `LiveState.begin`,
an immediate tap check). There is no typed phrase here: the user's click on the app's switch was the
confirmation (spec S-6), and the CLI keeps its phrase (ADR 0030; `run_cmd` never imports this module).

- `live()` is the tree's LiveState: False in a Rehearsal tree, before arming and after any end (one Live
  period per tree, ADR 0032; a stop's hook disarms and ends it for good).
- `sender` is the tree's one ActSender (Live-capable trees only): the link's outbox, the armed period's arm
  id, an in-memory undo journal, and `emit` = the running task's progress feed.
- A refused arm leaves `block` (the app's `live_block`); the tree then ends `live_refused`.
"""

from collections.abc import Awaitable, Callable
from typing import Any, Final, Literal

from hc.app.channel import LiveBlock
from hc.session.act_send import ActSender, UndoJournal
from hc.session.arming import ArmExchange
from hc.session.live import LiveState
from hc.session.live_arm import LiveRun, arm_live
from hc.session.stop import StopSwitch
from hc.session.tap_watch import TapWatch

SPAN_APP: Final = "menu-bar-app"
BLOCKS: Final[dict[str, LiveBlock]] = {
    "stop_tap_unhealthy": "stop_gesture", "secure_input": "stop_gesture", "not_trusted": "not_trusted",
}  # fmt: skip


def block_for(reason: str | None) -> LiveBlock:
    """A refusal reason (hc.session.live_text.REFUSAL_TEXT keys) → what the app shows; unknown →
    unavailable."""
    return BLOCKS.get(reason or "", "unavailable")


class TreeLive:
    def __init__(self, switch: StopSwitch, *, capable: bool, clock: Any,
                 sleep: Callable[[float], Awaitable[None]]) -> None:  # fmt: skip
        self.capable = capable is True
        self.switch, self._clock = switch, clock
        self.state = LiveState()
        self.exchange = ArmExchange(clock=clock, sleep=sleep, stopped=switch.is_stopped)
        self.sender: ActSender | None = None
        self.block: LiveBlock | None = None
        self._run: LiveRun | None = None

    def __call__(self) -> bool:
        return self.capable and self.state()

    def build_sender(self, link: Any, emit: Callable[[str], None]) -> ActSender | None:
        """Once the link exists (its outbox): the tree's one act sender, or None in a Rehearsal tree."""
        if not self.capable:
            return None
        self.sender = ActSender(stopped=self.switch.is_stopped, clock=self._clock, outbox=link.outbox,
                                arm_id=self.state.arm_id, emit=emit, timing=link.timing,
                                journal=UndoJournal())  # fmt: skip
        return self.sender

    async def arm(self, send: Any, peer: Any, tap: TapWatch, *, timing: Any) -> bool:
        """After the hello (Live-capable trees only): the stop hook first, then F036's arm. True when armed;
        otherwise `block` says why (unless a stop came first: the tree is ending anyway)."""
        if not self.capable:
            return False
        run = self._run = LiveRun(self.exchange, self.state, self.switch, send)
        run.install()  # first: a stop from here on ends a pending arm wait and disarms
        verdict = await arm_live(run, peer, tap, clock=self._clock, timing=timing, app=SPAN_APP)
        armed = verdict.armed and self.state.armed  # the tap check right after arming may have stopped it
        if not armed and not self.switch.stopped:
            self.block = block_for(verdict.reason)
        return armed

    def finish(self, reason: Literal["quit", "error"]) -> None:
        """Every end of the tree's body: disarm if still Live (idempotent)."""
        if self._run is not None:
            self._run.finish(reason)
