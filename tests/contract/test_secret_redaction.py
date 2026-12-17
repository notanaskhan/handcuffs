"""F037 rev 2 item 8: the ticket key and tickets never show in repr, str or ValidationError text."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from hc.wire.act import ActBody, BringForwardBody
from hc.wire.codec import parse
from hc.wire.session import HelloOkBody

ROOT = Path(__file__).parents[2]
VALID = ROOT / "protocol/fixtures/valid"
SECRET = "5ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7"
CASES = [
    ("act--press.json", ("ticket",)),
    ("bring_forward.json", ("ticket",)),
    ("hello_ok.json", ("ticket_key",)),
]


def with_secret(name: str, field: str) -> dict[str, object]:
    message = json.loads((VALID / name).read_text(encoding="utf-8"))
    message["body"][field] = SECRET
    return message


@pytest.mark.parametrize(("name", "fields"), CASES)
def test_repr_and_str_hide_the_secret(name: str, fields: tuple[str, ...]) -> None:
    message = parse(json.dumps(with_secret(name, fields[0])))
    for shown in (repr(message), str(message), repr(message.body), str(message.body)):
        assert SECRET not in shown


@pytest.mark.parametrize(("name", "fields"), CASES)
def test_validation_errors_hide_the_secret(name: str, fields: tuple[str, ...]) -> None:
    message = with_secret(name, fields[0])
    message["body"]["extra_field"] = 1  # any error, so the whole body is reported
    message["body"].pop("app", None)
    with pytest.raises(ValidationError) as info:
        parse(json.dumps(message))
    assert SECRET not in str(info.value) and SECRET not in repr(info.value)


@pytest.mark.parametrize("model", [ActBody, BringForwardBody, HelloOkBody])
def test_direct_model_errors_hide_the_secret(model: type) -> None:
    with pytest.raises(ValidationError) as info:
        model.model_validate({"ticket": SECRET, "ticket_key": SECRET, "nope": 1}, strict=True)
    assert SECRET not in str(info.value) and SECRET not in repr(info.value)
