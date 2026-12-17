"""F037 rev 2 item 1: one stdlib canonical writer, shared by wire.codec.dump and the ticket MAC."""

import json
from pathlib import Path

import pytest

from hc.core.canonical import canonical_bytes
from hc.wire.codec import dump, parse

ROOT = Path(__file__).parents[3]
VALID = sorted((ROOT / "protocol/fixtures/valid").glob("*.json"))


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.name)
def test_codec_dump_is_the_canonical_writer_plus_newline(path: Path) -> None:
    message = parse(path.read_text(encoding="utf-8"))
    line = dump(message)
    assert line.encode("utf-8") == canonical_bytes(json.loads(line)) + b"\n"


def test_canonical_format() -> None:
    value = {"b": [1, None, True], "a": "café \"\\\n\u0001", "\U0001f600": 0, "｡": 1}
    assert canonical_bytes(value) == (
        '{"a":"café \\"\\\\\\n\\u0001","b":[1,null,true],"｡":1,"\U0001f600":0}'.encode()
    )


@pytest.mark.parametrize("bad", ["\ud800", {"k": "x\udfff"}, {"\ud83d": 1}])
def test_lone_surrogate_raises_value_error(bad: object) -> None:
    with pytest.raises(ValueError):
        canonical_bytes(bad)


@pytest.mark.parametrize("bad", [1.5, float("nan"), {1: 2}, b"x", {"k": object()}])
def test_non_protocol_values_raise(bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        canonical_bytes(bad)
