"""F062 test support (docs/sprints/F062.md Rev 2 R9): the canary, its encodings, and wire acts and results.

The canary mixes ASCII, non-ASCII and a surrogate pair. `forms()` covers every way it could leak into a
file, a log or a span: UTF-8, UTF-16 LE/BE, JSON ASCII escapes, `repr` escapes, and the ASCII stem. Each
scanner test also runs a positive control (`planted()`), so a scan can never pass by searching wrongly.
"""

import json
from typing import Any

from hc.wire import codec
from hc.wire.codec import Act, ActResult

CANARY = "hc-cnry-Ǳ7f3a-é😀"  # F062 tests only (tests/guardrails/test_journal_static.py pins this)
STEM = "hc-cnry-"
FP = "fp_0123456789abcdef"


def forms(text: str = CANARY) -> list[bytes]:
    return [
        text.encode("utf-8"),
        text.encode("utf-16-le"),
        text.encode("utf-16-be"),
        json.dumps(text, ensure_ascii=True)[1:-1].encode("ascii"),
        ascii(text)[1:-1].encode("ascii"),
        STEM.encode("ascii"),
    ]


def leaks(blob: bytes | str, text: str = CANARY) -> list[int]:
    """Indexes of the forms found in `blob` (empty: no leak)."""
    data = blob.encode("utf-8", "surrogatepass") if isinstance(blob, str) else blob
    return [i for i, form in enumerate(forms(text)) if form in data]


def planted() -> list[bytes]:
    """One blob per form, each holding the canary in only that form (the positive control)."""
    return [b"x" + form + b"y" for form in forms()]


def act_dict(*, text: str = "more", op: str = "insert", agent: str = "agt_a", action_id: str = "act_1",
             bundle: str = "com.apple.Notes", pid: int = 4242,
             at: str = "end") -> dict[str, Any]:  # fmt: skip
    args: dict[str, Any]
    if op == "insert":
        args = {"op": "insert", "text": text, "at": at}
    elif op == "set":
        args = {"op": "set", "text": text}
    elif op == "replace_range":
        args = {
            "op": "replace_range",
            "text": text,
            "location": 0,
            "length": 3,
            "expect": "abc",
        }  # F063 v1.10
    elif op == "keys":
        args = {"op": "keys", "combo": "cmd+v"}
    elif op == "pick":
        args = {"op": "pick", "item": "Red"}
    elif op == "scroll":
        args = {"op": "scroll", "direction": "down", "amount": 3}
    elif op == "launch":
        args = {"op": "launch", "bundle_id": bundle}
    else:
        args = {"op": op}
    targeted = op not in ("keys", "launch", "scroll")
    return {
        "agent": agent, "id": "msg_0020actxyz01", "ts_ns": 1, "type": "act", "v": 1,
        "body": {"action_id": action_id, "app": {"bundle_id": bundle, "pid": pid}, "args": args,
                 "arm_id": "msg_0002armgolden", "decision_id": "dec_1", "expires_ns": 2_000_000_000,
                 "focus_fp": None, "gen": 1, "live": True, "task_seq": 1,
                 "target": {"fingerprint": FP, "ref": "e7"} if targeted else None,
                 "ticket": "0123456789abcdef" * 4},
    }  # fmt: skip


def make_act(**kw: Any) -> Act:
    message = codec.parse(json.dumps(act_dict(**kw)))
    assert isinstance(message, Act)
    return message


def result(a: Act, status: str = "verified", reason: str | None = None, *, act_us: int | None = 1200,
           range_: tuple[int, int] | None = None, agent: str | None = None) -> ActResult:  # fmt: skip
    rng = None if range_ is None else {"location": range_[0], "length": range_[1]}
    body = {"action_id": a.body.action_id, "status": status, "reason": reason, "ax_error": None,
            "readback": None, "act_us": None if status == "refused" else act_us, "verify_us": None,
            "range": rng, "via": None}  # fmt: skip
    message = {"agent": agent or a.agent, "id": "msg_resultaaaa1", "ts_ns": 1, "type": "act_result", "v": 1,
               "body": body}  # fmt: skip
    parsed = codec.parse(json.dumps(message))
    assert isinstance(parsed, ActResult)
    return parsed


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2
