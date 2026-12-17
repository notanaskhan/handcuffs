"""F101: every app-channel fixture against protocol/app/app-channel.schema.json (jsonschema, dev only).
The Swift codec checks the same files (HCAppCoreTests/AppChannelCodecTests)."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).parents[2] / "protocol/app"
SCHEMA = json.loads((ROOT / "app-channel.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA)
# A validator sees the parsed object, so a duplicate key is only refused by the codecs (CHANGELOG).
CODEC_ONLY = {"duplicate_key"}


def test_schema_is_valid() -> None:
    Draft202012Validator.check_schema(SCHEMA)


@pytest.mark.parametrize("path", sorted((ROOT / "fixtures/valid").glob("*.json")), ids=lambda p: p.stem)
def test_valid_fixtures_validate_and_are_canonical(path: Path) -> None:
    text = path.read_text()
    obj = json.loads(text)
    VALIDATOR.validate(obj)
    assert text == json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"


@pytest.mark.parametrize(
    "path", [p for p in sorted((ROOT / "fixtures/invalid").glob("*.json")) if p.stem not in CODEC_ONLY],
    ids=lambda p: p.stem,
)  # fmt: skip
def test_invalid_fixtures_fail_the_schema(path: Path) -> None:
    assert not VALIDATOR.is_valid(json.loads(path.read_text()))
