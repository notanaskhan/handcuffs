"""Message directions (plan.md section 3, F136). Two concepts, kept apart:

- wire directions, every type: who may ever send each type. `heartbeat` is the only type in both. These are
  what the plan table states; tests/contract/test_directions.py holds them equal to the plan and to Swift's
  `HCMessageType.clientToBrain` / `.brainToClient`.
- post-handshake filters: the wire sets minus the hello trio. `BrainServer.send` allows only BRAIN_SESSION
  (the handshake replies go through its own `_reply`); after `hello_ok` the server keeps only CLIENT_SESSION
  lines. Swift's `Bridge.brainToClient` / `.clientToBrain` are the same sets.
"""

HANDSHAKE = frozenset({"hello", "hello_ok", "hello_err"})
CLIENT_TO_BRAIN = frozenset(
    {
        "hello", "observation", "act_result", "bring_forward_done", "arm_result", "stop", "focus_changed",
        "user_activity", "confirm_reply", "listen_status", "transcript", "heartbeat",
    }
)  # fmt: skip
BRAIN_TO_CLIENT = frozenset(
    {
        "hello_ok", "hello_err", "observe", "act", "bring_forward", "arm", "disarm", "stopped", "overlay",
        "confirm_show", "listen", "heartbeat",
    }
)  # fmt: skip
CLIENT_SESSION = CLIENT_TO_BRAIN - HANDSHAKE
BRAIN_SESSION = BRAIN_TO_CLIENT - HANDSHAKE
