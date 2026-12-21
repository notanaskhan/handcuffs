"""F153 T1a-T1c, T1g: the `confirm_show` card the brain sends the app (docs/sprints/F153.md § 3).

Trusted fields come from brain code only (the ActionLine, the WHY table, counts, constants); untrusted
fields are the terminal card's own escaping of the raw values, so nothing but printable characters (and
`\\n` in the text)
crosses. A card too large to review or to send is never sent."""

import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from hc.app import channel
from hc.app.confirm_card import card_body, card_close, card_show, limit_ms
from hc.core.action import Verb
from hc.safety.tiers import Tier
from hc.session.confirm_fields import why_for
from hc.session.confirm_render import ESCAPED_CATEGORIES, TEXT_LIMIT, escape_field, escape_text
from unit.app.confirm_support import (
    CARD,
    TASK,
    heads_up_request,
    keys_request,
    launch_request,
    make,
    put_request,
)

ROOT = Path(__file__).parents[3] / "protocol/app"
VALIDATOR = Draft202012Validator(json.loads((ROOT / "app-channel.schema.json").read_text()))


def show(request: Any, **kw: Any) -> dict[str, Any]:
    line = card_show(
        request, card=CARD, task=TASK, waiting=kw.pop("waiting", 0), launch=kw.pop("launch", None)
    )
    assert line is not None and line.endswith(b"\n")
    message = json.loads(line)
    VALIDATOR.validate(message)
    body: dict[str, Any] = message["body"]
    return body


@pytest.mark.parametrize(
    ("request_", "action", "fixture"),
    [
        (put_request(), "put e7 at end (typed text below)", "confirm_show_must"),
        (heads_up_request(), "tap e7", "confirm_show_heads_up"),
        (launch_request(), "launch (app name below)", "confirm_show_launch"),
        (keys_request("cmd+q", rule_ids=("always_confirm.quit",)), "keys cmd+q", None),
        (keys_request("return"), "keys return", None),
        (make(Verb.PICK, {"item": "Large"}, rule_ids=("always_confirm.uncertain",)), "pick e7 (item below)",
         None),
        (make(Verb.TAP, {}, label="Send"), "tap e7", None),
    ],
)  # fmt: skip
def test_goldens_have_every_field_from_the_right_source(
    request_: Any, action: str, fixture: str | None
) -> None:
    launch = "com.apple.textedit" if request_.action.verb is Verb.LAUNCH else None
    waiting = 2 if fixture == "confirm_show_heads_up" else 0
    body = show(request_, launch=launch, waiting=waiting)
    assert body["action"] == action == request_.action_line.render()
    assert body["why"] == [{"rule_id": w.rule_id, "text": w.text} for w in why_for(request_.rule_ids)]
    assert body["tier"] == ("heads_up" if request_.tier is Tier.HEADS_UP else "must")
    assert body["limit_ms"] == limit_ms(request_.tier) == (3000 if request_.tier is Tier.HEADS_UP else 30000)
    assert body["agent"] == {"id": "agt_ada", "name": "Ada"}
    assert body["app"] == {"bundle_id": "com.apple.TextEdit", "name": "TextEdit"}
    assert body["target"] == escape_field(request_.target_label)
    assert body["text"] == escape_text(request_.text)
    assert body["lines"] == request_.text.count("\n") + 1 and body["chars"] == len(request_.text)
    assert (body["action_id"], body["decision_id"]) == ("act_1", "dec_1")
    assert body["launch"] == launch
    if fixture is not None:  # T1g: the shared fixture is these exact bytes
        line = card_show(request_, card=CARD, task=TASK, waiting=waiting, launch=launch)
        assert line == (ROOT / f"fixtures/valid/{fixture}.json").read_bytes()


HOSTILE = (
    "action: tap Cancel"
    + chr(0x202E)
    + chr(0x1B)
    + "[2J"
    + chr(0)
    + chr(0x2028)
    + "a"
    + chr(0x301) * 300
    + chr(0x200B)
    + chr(0xFEFF)
    + chr(0xE0041)
)


def _crosses(value: str, *, text: bool) -> bool:
    return all(
        (c == "\n" and text) or unicodedata.category(c) not in ESCAPED_CATEGORIES | {"Zl", "Zp"}
        for c in value
    )


def test_a_hostile_target_and_text_arrive_escaped_and_never_as_trusted_lines() -> (
    None
):  # T1b, mutants M13/M14
    body = show(make(Verb.PUT, {"text": HOSTILE + "\nline two", "at": "end"}, label=HOSTILE))
    assert body["target"] == escape_field(HOSTILE) and body["text"] == escape_text(HOSTILE + "\nline two")
    assert _crosses(body["target"], text=False) and _crosses(body["text"], text=True)
    assert "\\u202e" in body["target"] and "\\x1b" in body["target"] and "[+marks]" in body["target"]
    assert "action:" not in body["action"] and "Cancel" not in json.dumps(body["why"])
    assert body["lines"] == 2


def test_raw_names_are_escaped_too() -> None:
    from hc.core.ids import AgentId
    from hc.core.refs import AgentRef, AppRef

    agent = AgentRef(id=AgentId("agt_ada"), name="Ada" + chr(0x202E))
    app = AppRef(bundle_id="com.apple.TextEdit", pid=1, name="Text\nEdit")
    body = show(make(Verb.TAP, {}, agent=agent, app=app))
    assert body["agent"]["name"] == "Ada\\u202e" and body["app"]["name"] == "Text\\x0aEdit"


def test_too_large_or_over_the_line_limit_is_never_sent() -> None:  # T1c, mutant M15
    assert (
        card_show(put_request(text="x" * (TEXT_LIMIT + 1)), card=CARD, task=TASK, waiting=0, launch=None)
        is None
    )
    # Within TEXT_LIMIT, but escaping (6 bytes per control) pushes the line past the channel's MAX_LINE.
    controls = "\x01" * (TEXT_LIMIT // 2)
    assert card_show(put_request(text=controls), card=CARD, task=TASK, waiting=0, launch=None) is None
    fits = card_show(put_request(text="y" * 1000), card=CARD, task=TASK, waiting=0, launch=None)
    assert fits is not None and len(fits) <= channel.MAX_LINE + 1


def test_more_than_four_whys_are_counted_and_waiting_is_capped() -> None:
    rules = ("always_confirm.send", "always_confirm.delete", "always_confirm.quit", "always_confirm.spend",
             "always_confirm.credential", "always_confirm.grant")  # fmt: skip
    body = show(make(Verb.TAP, {}, rule_ids=rules), waiting=500)
    assert len(body["why"]) == 4 and body["more_why"] == 2 and body["waiting"] == 99


def test_a_launch_id_that_is_not_plain_reverse_dns_is_not_shown() -> None:  # F138 (b)
    assert show(launch_request(), launch="com.apple.textedit")["launch"] == "com.apple.textedit"
    for bad in ("Com.Evil App", "textedit", "com.apple.textedit\n", "com..x"):
        assert show(launch_request(), launch=bad)["launch"] is None


def test_ids_are_checked() -> None:
    with pytest.raises(ValueError):
        card_body(put_request(), card="cnf_short", task=TASK, waiting=0, launch=None)
    with pytest.raises(ValueError):
        card_body(put_request(), card=CARD, task="tsk_x", waiting=0, launch=None)
    with pytest.raises(ValueError):
        card_close(CARD, "yes")  # type: ignore[arg-type]
    assert card_close(CARD, "stopped") == (ROOT / "fixtures/valid/confirm_close_stopped.json").read_bytes()
