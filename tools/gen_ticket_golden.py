"""F037: write the cross-language gate-ticket golden (protocol/fixtures/tickets/golden.json).

    uv run --locked python tools/gen_ticket_golden.py

Stdlib only and independent of hc: canonical JSON is `json.dumps(sort_keys, compact, ensure_ascii=False)`
in UTF-8, the MAC is HMAC-SHA256 over the 32 raw key bytes (ADR 0009). The key is FAKE on purpose: the
ASCII bytes of "NOT-A-REAL-KEY-handcuffs-golden!". The Python and Swift tests recompute every value here.
"""

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "protocol/fixtures/tickets/golden.json"
FAKE_KEY = b"NOT-A-REAL-KEY-handcuffs-golden!"
assert len(FAKE_KEY) == 32

CANONICAL: list[tuple[str, dict[str, Any]]] = [
    ("nfc-vs-nfd", {"nfc": "café", "nfd": "café"}),
    ("escapes", {"s": '" \\ \n \u0001 \t \b \f \r \u001f \u007f /  '}),
    (
        "nested-args-null-fingerprint",
        {"args": {"op": "insert", "deep": {"a": [1, {"b": None}, []]}}, "fingerprint": None},
    ),  # fmt: skip
    # U+FF61 sorts before U+1F600 by code point, after it by UTF-16 code unit (0xD83D < 0xFF61).
    ("key-order", {"｡": 1, "\U0001f600": 2, "a": 3, "Z": 4, "é": 5, "é": 6}),
    (
        "numbers-and-bools",
        {"min": -9223372036854775808, "max": 9223372036854775807, "zero": 0, "t": True, "f": False},
    ),  # fmt: skip
]

NFD_TEXT = 'Café "q" \\ line\nnext \u0001 \U0001f642'
NFC_TEXT = 'Café "q" \\ line\nnext \u0001 \U0001f642'


def _act(text: str) -> dict[str, Any]:
    return {"v": 1, "id": "msg_golden0001", "agent": "agt_golden", "ts_ns": 1, "type": "act",
            "body": {"action_id": "act_golden1", "decision_id": "dec_golden1", "live": True,
                     "arm_id": "msg_goldenarm1", "expires_ns": 2000000001,
                     "app": {"bundle_id": "com.example.Golden", "pid": 4242}, "gen": 41,
                     "target": {"ref": "e7", "fingerprint": "fp_0123456789abcdef"},
                     "focus_fp": "fp_0123456789abcdef", "task_seq": 7,
                     "args": {"op": "insert", "text": text, "at": "end"}}}  # fmt: skip


def _bring_forward() -> dict[str, Any]:
    return {"v": 1, "id": "msg_golden0002", "agent": "agt_golden", "ts_ns": 2, "type": "bring_forward",
            "body": {"action_id": "act_golden2", "decision_id": "dec_golden2",
                     "arm_id": "msg_goldenarm1", "expires_ns": 2000000002,
                     "app": {"bundle_id": "com.example.Golden", "pid": 4242}, "wait_ms": 300,
                     "hold": True, "task_seq": 7}}  # fmt: skip  # F053 v1.5 hold, F185 v1.9 task_seq: in the MAC


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def mac_input(message: dict[str, Any]) -> bytes:
    body = {k: v for k, v in message["body"].items() if k != "ticket"}
    return canonical({"v": 1, "type": message["type"], "agent": message["agent"], "body": body})


def mac(data: bytes) -> str:
    return hmac.new(FAKE_KEY, data, hashlib.sha256).hexdigest()


def golden() -> dict[str, Any]:
    cases = [{"name": n, "value": v, "canonical_hex": canonical(v).hex(), "mac": mac(canonical(v))}
             for n, v in CANONICAL]  # fmt: skip
    messages = []
    for name, message in (("act-insert-nfd", _act(NFD_TEXT)), ("bring-forward", _bring_forward())):
        data = mac_input(message)
        message["body"]["ticket"] = mac(data)
        messages.append({"name": name, "message": message, "mac_input_hex": data.hex(), "valid": True})
    # Same ticket, text in NFC: the bytes differ, so it must be refused (nothing normalises).
    nfc = _act(NFC_TEXT)
    nfc["body"]["ticket"] = messages[0]["message"]["body"]["ticket"]
    messages.append({"name": "act-insert-nfc-with-nfd-ticket", "message": nfc,
                     "mac_input_hex": mac_input(nfc).hex(), "valid": False})  # fmt: skip
    return {
        "note": "FAKE key for tests only: hex of the ASCII text NOT-A-REAL-KEY-handcuffs-golden! (ADR 0009)",
        "key": FAKE_KEY.hex(),
        "canonical": cases,
        "messages": messages,
    }


def render() -> str:
    return json.dumps(golden(), indent=1, sort_keys=True, ensure_ascii=True) + "\n"


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(), encoding="utf-8")
