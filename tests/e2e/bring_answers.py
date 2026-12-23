"""interact (input_front): what a fake client answers to `bring_forward` (ok, already in front: fixed in
place) and `bring_back` (none: nothing was held away from home). None for any other message."""

from typing import Any

BRING_TYPES = ("bring_forward", "bring_forward_done", "bring_back", "bring_back_done")


def bring_answer(message: dict[str, Any]) -> dict[str, Any] | None:
    head = {"agent": message.get("agent"), "ts_ns": 1, "v": 1}
    action_id = message.get("body", {}).get("action_id")
    if message.get("type") == "bring_forward":
        body = {"action_id": action_id, "status": "ok", "reason": None, "home_bundle_id": None,
                "reach_us": 1000, "return_us": None}  # fmt: skip
        return {**head, "id": "msg_bfdone000001", "type": "bring_forward_done", "body": body}
    if message.get("type") == "bring_back":
        body = {"action_id": action_id, "status": "none", "reason": None, "return_us": None}
        return {**head, "id": "msg_bbdone000001", "type": "bring_back_done", "body": body}
    return None


def act_verified(message: dict[str, Any]) -> dict[str, Any]:
    """The act's `act_result`: verified (moved here from test_run_cli_live_confirm for its size)."""
    body = {"action_id": message["body"]["action_id"], "status": "verified", "reason": None, "ax_error": None,
            "readback": None, "act_us": 1200, "verify_us": 300, "range": None, "via": None}  # fmt: skip
    return {"agent": message["agent"], "id": "msg_actresult0001", "ts_ns": 1, "v": 1, "type": "act_result",
            "body": body}  # fmt: skip
