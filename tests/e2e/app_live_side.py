"""F120 test helper: a fake hc-client for Live app trees (FakeSpawner behaviour). It answers `arm` (or not),
every `observe` with a rising gen (like the real client, whose gens rise for its process life), every `act`
with `verified` (or a scripted status), and every `task_cancel` with its ack. It records every message."""

import asyncio
import copy
from collections.abc import Sequence
from typing import Any

from e2e.support import FakeChild, observation_for

LIVE_TYPES = (
    "hello",
    "observe",
    "observation",
    "arm",
    "disarm",
    "arm_result",
    "task_cancel",
    "task_cancelled",
)


def _msg(
    kind: str, body: dict[str, Any], *, agent: str = "agt_session", ident: str = "msg_fakelive0001"
) -> Any:
    return {"agent": agent, "id": ident, "ts_ns": 1, "v": 1, "type": kind, "body": body}


class LiveClient:
    def __init__(self, *, answer: str | None = "armed", reason: str | None = None,
                 caps: Sequence[str] = ("stop_tap",), tap: str = "ok", act_status: str = "verified",
                 act_reason: str | None = None, on_arm: str = "answer",
                 tap_after_ready: str | None = None) -> None:  # fmt: skip
        self.answer, self.reason, self.caps, self.tap = answer, reason, tuple(caps), tap
        self.act_status, self.act_reason, self.on_arm = act_status, act_reason, on_arm
        self.tap_after_ready = tap_after_ready
        self.observes = 0
        self.arm_seen = asyncio.Event()
        self.conn: Any = None

    async def __call__(self, child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = self.caps, self.tap, LIVE_TYPES
        conn = self.conn = await child.connect()
        while True:
            try:
                message = await conn.recv(timeout=120)
            except Exception:  # EOF: the brain closed the session
                return None
            child.requests.append(copy.deepcopy(message))
            kind = message["type"]
            if kind == "arm":
                self.arm_seen.set()
                if self.on_arm == "stop":  # hold the answer back; stop meanwhile
                    await conn.send(_msg("stop", {"source": "gesture"}, ident="msg_stopduringarm"))
                elif self.on_arm == "hold":
                    continue
                elif self.answer is not None:
                    body = {"reply_to": message["id"], "status": self.answer, "reason": self.reason}
                    await conn.send(_msg("arm_result", body, ident="msg_armresult0001"))
            elif kind == "act":
                body = {"action_id": message["body"]["action_id"], "status": self.act_status,
                        "reason": self.act_reason, "ax_error": None, "readback": None, "act_us": 1200,
                        "verify_us": 300, "range": None, "via": None}  # fmt: skip
                await conn.send(_msg("act_result", body, agent=message["agent"], ident="msg_actresult0001"))
            elif kind == "observe":
                self.observes += 1
                await conn.send(observation_for(message, "observation", gen=40 + self.observes))
            elif kind == "task_cancel":
                body = {"task_seq": message["body"]["task_seq"], "released": 0, "failed": 0, "hold": "none"}
                await conn.send(_msg("task_cancelled", body, agent=message["agent"], ident="msg_" + "a" * 16))

    async def heartbeat(self, tap: str) -> None:
        """One extra heartbeat with this `tap` (the brain's TapWatch reads every heartbeat)."""
        await self.conn.send(_msg("heartbeat", {"seq": 900, "tap": tap}, ident="msg_tapchange0001"))


def requests(child: FakeChild, kind: str) -> list[dict[str, Any]]:
    return [m for m in child.requests if m["type"] == kind]
