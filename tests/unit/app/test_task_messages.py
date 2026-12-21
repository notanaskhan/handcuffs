"""F180 app channel v1.1, brain side: progress and result encode to the shared fixture bytes; anything
out of range is refused, never sent or truncated; labels count Unicode scalars (not graphemes or UTF-16)."""

import json
from pathlib import Path

import pytest

from hc.app import task_messages as tm

FIXTURES = Path(__file__).parents[3] / "protocol/app/fixtures"
TID = "tsk_A1b2C3d4E5f6G7h8"


def body(name: str) -> dict[str, object]:
    return dict(json.loads((FIXTURES / name).read_text())["body"])


def progress(**kw: object) -> tm.Progress:
    base: dict[str, object] = {"task": TID, "agent": "agt_cli", "app": "com.apple.Notes", "step": 1,
                               "verb": "tap", "kind": "would_do", "label": "Add"}  # fmt: skip
    base.update(kw)
    return tm.Progress(**base)  # type: ignore[arg-type]


def result(**kw: object) -> tm.Result:
    base: dict[str, object] = {"task": TID, "agent": "agt_cli", "outcome": "done", "reason": None,
                               "planned": 2, "denied": 0}  # fmt: skip
    base.update(kw)
    return tm.Result(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "name",
    ["progress_would_do", "progress_label_null", "progress_denied", "progress_label_80_emoji", "result_done",
     "result_cancelled_confirm", "result_stopped", "result_failed_busy", "result_failed_gave_up",
     "result_cancelled_needs_answer", "result_stopped_replaced"],
)  # fmt: skip
def test_encoders_write_the_fixture_bytes(name: str) -> None:
    fields = body(f"valid/{name}.json")
    encoded = (tm.encode_progress(tm.Progress(**fields)) if name.startswith("progress")  # type: ignore[arg-type]
               else tm.encode_result(tm.Result(**fields)))  # type: ignore[arg-type]  # fmt: skip
    assert encoded == (FIXTURES / f"valid/{name}.json").read_bytes()


def test_label_limit_is_unicode_scalars() -> None:
    eighty = "é" * 20 + "\U0001f600" * 40  # 80 scalars, 60 graphemes, 120 UTF-16 units
    assert len(eighty) == 80
    tm.encode_progress(progress(label=eighty))
    with pytest.raises(ValueError):
        tm.encode_progress(progress(label=eighty + "́"))


@pytest.mark.parametrize(
    "bad",
    [{"task": "tsk_short"}, {"task": TID + "\n"}, {"agent": "cli"}, {"app": "bad app"}, {"step": 0},
     {"step": 1000}, {"step": True}, {"verb": "post"}, {"kind": "did"}, {"label": ""}, {"label": "x" * 81}],
)  # fmt: skip
def test_bad_progress_is_never_encoded(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        tm.encode_progress(progress(**bad))


@pytest.mark.parametrize(
    "bad",
    [{"outcome": "great"}, {"reason": "because"}, {"planned": -1}, {"denied": 1000}, {"planned": 1.0},
     {"task": "x"}, {"agent": "agt_"}],
)  # fmt: skip
def test_bad_result_is_never_encoded(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        tm.encode_result(result(**bad))


def test_enums_match_the_schema() -> None:
    schema = json.loads((FIXTURES.parent / "app-channel.schema.json").read_text())["$defs"]
    assert tuple(schema["progress"]["properties"]["body"]["properties"]["verb"]["enum"]) == tm.VERBS
    assert tuple(schema["progress"]["properties"]["body"]["properties"]["kind"]["enum"]) == tm.KINDS
    result_body = schema["result"]["properties"]["body"]["properties"]
    assert tuple(result_body["outcome"]["enum"]) == tm.OUTCOMES
    assert tuple(result_body["reason"]["enum"]) == (None, *tm.REASONS)


@pytest.mark.parametrize("outcome", ["done", "partial", "failed", "cancelled"])
def test_replaced_is_only_ever_a_stopped_reason(outcome: str) -> None:
    """F185 (app channel 1.3): `replaced` goes with `stopped` only; the schema's if/then says the same."""
    tm.encode_result(result(outcome="stopped", reason="replaced"))
    with pytest.raises(ValueError):
        tm.encode_result(result(outcome=outcome, reason="replaced"))


def test_the_schema_ties_replaced_to_stopped() -> None:
    schema = json.loads((FIXTURES.parent / "app-channel.schema.json").read_text())
    body = schema["$defs"]["result"]["properties"]["body"]
    rules = body["allOf"]  # F153 (1.4) adds its own if/then beside this one
    assert {"if": {"properties": {"reason": {"const": "replaced"}}, "required": ["reason"]},
            "then": {"properties": {"outcome": {"const": "stopped"}}}} in rules  # fmt: skip
    card = {"enum": ["declined", "confirm_timeout"]}
    assert {"if": {"properties": {"reason": card}, "required": ["reason"]},
            "then": {"properties": {"outcome": {"const": "cancelled"}}}} in rules  # fmt: skip
