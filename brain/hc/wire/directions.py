"""Message directions (plan.md section 3, F136). Two concepts, kept apart:

- wire directions, every type (F053 v1.5 adds bring_back, bring_back_done; F102 v1.7 listen,
  listen_status; F185 v1.9 task_cancel, task_cancelled; F191 v1.12 apps, apps_result;
  vision-core v1.15 screen, hit_test, input and their results; ADR 0088 v1.23 audio_begin, audio_frame,
  audio_end; v1.24 map, map_result): who may ever send
  each type. `heartbeat` is the only type in both. These are what the plan table states;
  tests/contract/test_directions.py holds them equal to the plan and to Swift's
  `HCMessageType.clientToBrain` / `.brainToClient`.
- post-handshake filters: the wire sets minus the hello trio. `BrainServer.send` allows only BRAIN_SESSION
  (the handshake replies go through its own `_reply`); after `hello_ok` the server keeps only CLIENT_SESSION
  lines. Swift's `Bridge.brainToClient` / `.clientToBrain` are the same sets.
"""

HANDSHAKE = frozenset({"hello", "hello_ok", "hello_err"})
CLIENT_TO_BRAIN = frozenset(
    {
        "hello", "observation", "act_result", "bring_forward_done", "bring_back_done", "arm_result", "stop",
        "focus_changed", "user_activity", "confirm_reply", "listen_status", "transcript", "heartbeat",
        "audio_begin", "audio_frame", "audio_end",
        "task_cancelled", "apps_result", "screen_result", "hit_result", "input_result", "map_result",
    }
)  # fmt: skip
BRAIN_TO_CLIENT = frozenset(
    {
        "hello_ok", "hello_err", "observe", "act", "bring_forward", "bring_back", "arm", "disarm", "stopped",
        "overlay", "confirm_show", "listen", "heartbeat", "task_cancel", "apps",
        "screen", "hit_test", "input", "map",
    }
)  # fmt: skip
CLIENT_SESSION = CLIENT_TO_BRAIN - HANDSHAKE
BRAIN_SESSION = BRAIN_TO_CLIENT - HANDSHAKE
