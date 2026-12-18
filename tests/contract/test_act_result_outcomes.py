"""F061 T21 (docs/sprints/F061.md § 3): every valid act_result fixture parses and classifies; the failed ones
map to D1's rows by their act_us."""

import json
from pathlib import Path

import pytest

from hc.core.action import Verb
from hc.session.outcome import Effect, Kind, classify
from hc.wire.codec import ActResult, parse

FIXTURES = Path(__file__).resolve().parents[2] / "protocol/fixtures/valid"
NAMES = sorted(p.name for p in FIXTURES.glob("act_result--*.json"))


def test_there_are_fixtures() -> None:
    assert len(NAMES) >= 8


@pytest.mark.parametrize("name", NAMES)
def test_every_fixture_classifies(name: str) -> None:
    message = parse((FIXTURES / name).read_text(encoding="utf-8"))
    assert isinstance(message, ActResult)
    body = message.body
    for verb in (Verb.TAP, Verb.PUT, Verb.KEYS, Verb.LAUNCH):
        got = classify(verb, body.status, body.reason, body.act_us, bound=True)
        assert got.kind in Kind and got.effect in Effect


@pytest.mark.parametrize(
    ("name", "effect"),
    [("act_result--failed.json", Effect.MAYBE), ("act_result--failed-mismatch.json", Effect.MAYBE),
     ("act_result--failed-stale.json", Effect.NONE)],
)  # fmt: skip
def test_failed_fixtures(name: str, effect: Effect) -> None:
    body = json.loads((FIXTURES / name).read_text(encoding="utf-8"))["body"]
    got = classify(Verb.PUT, body["status"], body["reason"], body["act_us"], bound=True)
    assert got.kind is Kind.FAILED and got.effect is effect and got.cause is not None
    assert got.cause.value == body["reason"]
