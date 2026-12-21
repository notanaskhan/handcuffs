"""F191 step 4: the largest `apps_result` the schema allows, as one canonical line (shared by the size test
and the parse timing)."""

import json

ENTRIES, PIDS, NAME, ID_LEN = 2000, 16, 128, 255


def worst_case_line() -> str:
    apps = []
    for i in range(ENTRIES):
        stem = f"a{i:04d}."
        apps.append({"bundle_id": stem + "x" * (ID_LEN - len(stem)), "installed": True,
                     "name": "\u0001" * NAME,
                     "pids": [2147483647 - k - 16 * i for k in range(PIDS)]})  # fmt: skip
    message = {"agent": "agt_cli", "body": {"apps": apps, "reason": None, "reply_to": "msg_0060apps",
                                            "status": "listed", "truncated": True},
               "id": "msg_0061appsresult", "ts_ns": 1, "type": "apps_result", "v": 1}  # fmt: skip
    return json.dumps(message, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
