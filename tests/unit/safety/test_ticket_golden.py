"""F037: the cross-language ticket golden (protocol/fixtures/tickets/golden.json). Swift checks the same file."""

import hashlib
import hmac
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from hc.core.canonical import canonical_bytes
from hc.safety.tickets import mac_input
from hc.wire.codec import dump, parse
from unit.safety.ticket_support import reference_verify

ROOT = Path(__file__).parents[3]
GOLDEN_PATH = ROOT / "protocol/fixtures/tickets/golden.json"
GOLDEN: dict[str, Any] = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
KEY = bytes.fromhex(GOLDEN["key"])


def _generator() -> Any:
    spec = importlib.util.spec_from_file_location("gen_ticket_golden", ROOT / "tools/gen_ticket_golden.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_golden_file_is_what_the_generator_writes() -> None:
    assert GOLDEN_PATH.read_text(encoding="utf-8") == _generator().render()


def test_golden_key_is_obviously_fake() -> None:
    assert KEY == b"NOT-A-REAL-KEY-handcuffs-golden!"


@pytest.mark.parametrize("case", GOLDEN["canonical"], ids=lambda c: c["name"])
def test_canonical_writer_matches_the_golden_bytes_and_mac(case: dict[str, Any]) -> None:
    data = canonical_bytes(case["value"])
    assert data.hex() == case["canonical_hex"]
    assert hmac.new(KEY, data, hashlib.sha256).hexdigest() == case["mac"]


@pytest.mark.parametrize("case", GOLDEN["messages"], ids=lambda c: c["name"])
def test_golden_messages_decode_and_verify(case: dict[str, Any]) -> None:
    message = parse(json.dumps(case["message"]))  # schema-valid wire messages, decoded strictly
    decoded = json.loads(dump(message))
    body = {k: v for k, v in decoded["body"].items() if k != "ticket"}
    data = mac_input(decoded["type"], decoded["agent"], body)
    assert data.hex() == case["mac_input_hex"]
    assert reference_verify(KEY.hex(), decoded) is case["valid"]


def test_nfd_and_nfc_messages_differ_only_in_text_bytes() -> None:
    nfd, _, nfc = GOLDEN["messages"]
    assert nfd["message"]["body"]["ticket"] == nfc["message"]["body"]["ticket"]
    assert nfd["mac_input_hex"] != nfc["mac_input_hex"]
