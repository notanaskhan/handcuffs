"""F030 safety through the real turn path: trimmed and unknown refs, stale focus, risk memory, canaries."""

import logging
from typing import Any

import pytest

from hc.session import run_text as text
from hc.session.session import UNKNOWN_REF
from unit.session.run_support import (
    CANARY,
    FakeLink,
    element,
    labels_off,
    lines,
    new_session,
    observation,
    turn,
)

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


WHO = "[cli · Notes]"
FOCUSED = element("e7", "AXTextArea", None, flags=("enabled", "editable", "focused"), near="Shopping")


def big_table() -> list[dict[str, Any]]:
    """A focused field, many labelled buttons, and offscreen Send and Delete rows (trimmed first)."""
    rows = [FOCUSED]
    rows += [element(f"e{n}", "AXButton", f"Folder number {n} with a long label") for n in range(10, 210)]
    rows += [element("e300", "AXButton", "Send", flags=("enabled", "offscreen")),
             element("e301", "AXButton", "Delete", flags=("enabled", "offscreen"))]  # fmt: skip
    return rows


def spy_gate(session: Any) -> list[Any]:
    seen: list[Any] = []
    real = session.gate.decide

    async def decide(act: Any, ctx: Any) -> Any:
        seen.append(act.target)
        return await real(act, ctx)

    session.gate.decide = decide
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("ref", ["e300", "e301", "e999"])
async def test_trimmed_send_or_delete_row_named_by_the_model_is_refused_before_the_gate(ref: str) -> None:
    session = new_session()
    seen = spy_gate(session)
    run = await turn(lines(f"tap {ref}", 'put e7 "x" at end'), session=session, budget=1600,
                     reply=observation(elements=big_table()))  # fmt: skip
    assert run.code == 0, run.text()
    denied, ok = run.events
    assert denied["rule_ids"] == [UNKNOWN_REF] and denied["event"] == "denied"
    assert ok["event"] == "planned" and seen == ["e7"]  # the gate never saw the refused ref
    assert any(f"denied: {UNKNOWN_REF}  {WHO} tap {ref}" in line for line in run.out)
    (span,) = [row for row in run.spans.rows if row["span"] == "prompt"]
    assert span["trimmed_rows"] > 0


@pytest.mark.asyncio
async def test_select_all_then_erase_asks_through_the_one_gate() -> None:
    # The erase is a put: after cmd+a the focus is stale, so a focus-typed erase is denied outright (below).
    run = await turn(lines("keys cmd+a", 'put e7 "x" at end'))
    first, second = run.events
    assert first["would"] == "allow" or first["outcome"] == "rehearse"
    assert second["would"] == "confirm_must" and "risk.select_all_erase" in second["rule_ids"]
    assert any("would ask you first" in line for line in run.out)


@pytest.mark.asyncio
async def test_tab_then_a_typing_key_is_denied() -> None:
    run = await turn(lines("keys tab", "keys a"))
    tab, typed = run.events
    assert tab["event"] == "planned" and typed["event"] == "denied"
    assert typed["rule_ids"][0] == "deny.secure_field"  # focus unknown after tab: only non-editing keys


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["space", "return"])
async def test_tab_then_space_or_return_is_denied_with_sends_off(key: str) -> None:
    run = await turn(lines("keys tab", f"keys {key}"), session=labels_off(new_session()))
    assert [e["event"] for e in run.events] == ["planned", "denied"]


# F194 siblings (contract Rev 1 item 2): a stale Return looks once more. With no focus in that look its tuple
# is today's; with the text area focused it is judged there (a send with Sends off: still denied). F188: these
# rows pin Sends off with labels_off (the built-in labels are all on now).
STALE_RETURN = ["deny.secure_field", "label.sends", "always_confirm.send", "name_floor.unknown"]


@pytest.mark.asyncio
async def test_tab_then_return_with_no_fresh_focus_keeps_the_stale_deny() -> None:
    reply = observation()
    blind = [
        {**e, "flags": [f for f in e["flags"] if f != "focused"]}
        for e in reply.model_dump()["body"]["elements"]
    ]
    link = FakeLink(reply, step_reply=observation(elements=blind))
    run = await turn(lines("keys tab", "keys return"), link=link, session=labels_off(new_session()))
    assert [(e["event"], e["rule_ids"]) for e in run.events] == [("planned", []), ("denied", STALE_RETURN)]
    assert len(link.step_observes()) == 1


@pytest.mark.asyncio
async def test_tab_then_return_judged_on_the_fresh_text_area() -> None:
    run = await turn(lines("keys tab", "keys return"), session=labels_off(new_session()))
    assert [(e["event"], e["rule_ids"]) for e in run.events] == [
        ("planned", []), ("denied", ["label.sends"])]  # fmt: skip  # policy 2026-12-23: Notes = newline
    assert len(run.link.step_observes()) == 1


@pytest.mark.asyncio
async def test_select_all_then_delete_key_is_denied_with_stale_focus() -> None:
    run = await turn(lines("keys cmd+a", "keys delete"))
    assert [e["event"] for e in run.events] == ["planned", "denied"]
    assert run.events[1]["rule_ids"][0] == "deny.secure_field"


@pytest.mark.asyncio
async def test_focused_button_space_then_space_judges_the_second_with_unknown_focus() -> None:
    rows = [element("e5", "AXButton", "Open", flags=("enabled", "focused"))]
    run = await turn(lines("keys space", "keys space"), reply=observation(elements=rows))
    second = run.events[1]
    assert second["event"] == "denied" and second["rule_ids"][0] == "deny.secure_field"


@pytest.mark.asyncio
async def test_shortcut_then_a_letter_is_judged_with_unknown_focus() -> None:
    run = await turn(lines("keys cmd+l", "keys a"))
    assert run.events[1]["event"] == "denied" and run.events[1]["rule_ids"][0] == "deny.secure_field"


@pytest.mark.asyncio
async def test_password_field_after_a_shortcut_hits_the_secure_hard_deny() -> None:
    # cmd+f may move focus into the password field; whatever it did, typing after it is never allowed.
    rows = [FOCUSED, element("e19", "AXTextField", "Password", flags=("enabled", "editable"), secure=True)]
    run = await turn(lines("keys cmd+f", "keys a", 'put e19 "hunter2" at end'),
                     reply=observation(elements=rows))  # fmt: skip
    _, typed, put = run.events
    assert typed["event"] == put["event"] == "denied"
    assert typed["rule_ids"][0] == put["rule_ids"][0] == "deny.secure_field"


@pytest.mark.asyncio
async def test_only_the_first_letter_is_judged_with_known_focus() -> None:
    run = await turn(lines("keys h", "keys i"))
    assert [e["event"] for e in run.events] == ["planned", "denied"]
    assert run.events[1]["rule_ids"][0] == "deny.secure_field"


@pytest.mark.asyncio
async def test_wait_makes_the_next_keystroke_judged_with_unknown_focus() -> None:
    # `look` keeps focus, so only the wait can make `keys b` judged with unknown focus.
    run = await turn(lines("look", "wait 2", "keys b"))
    assert [e["event"] for e in run.events][1:] == ["planned", "denied"]
    assert run.events[2]["rule_ids"][0] == "deny.secure_field"


@pytest.mark.asyncio
async def test_look_alone_keeps_focus_for_the_next_keystroke() -> None:
    run = await turn(lines("look", "keys b"))
    assert run.events[1]["event"] == "planned"


@pytest.mark.asyncio
async def test_without_tab_a_typing_key_in_the_focused_field_plans() -> None:
    run = await turn(lines("keys a"))
    assert [e["event"] for e in run.events] == ["planned"]


@pytest.mark.asyncio
async def test_sends_off_shows_a_label_deny_in_rehearsal() -> None:
    rows = [FOCUSED, element("e2", "AXButton", "Send")]
    run = await turn(lines("tap e2"), reply=observation(elements=rows), session=labels_off(new_session()))
    (event,) = run.events
    assert event["event"] == "denied" and event["rule_ids"][0] == "label.sends"


@pytest.mark.asyncio
async def test_table_gen_and_fingerprints_seen_by_the_gate_match_the_observation() -> None:
    session = new_session()
    seen: list[tuple[int, str]] = []
    real = session.submit

    async def submit(act: Any) -> Any:
        seen.append((session.resolver.table_gen(), session.resolver.fingerprint("e7")))
        return await real(act)

    session.submit = submit  # type: ignore[method-assign]
    await turn(lines("tap e1"), session=session)
    assert seen == [(41, "fp_0123456789abcdef")]


@pytest.mark.asyncio
async def test_canary_in_task_and_label_never_reaches_spans_logs_or_stderr(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    rows = [FOCUSED, element("e1", "AXButton", f"Open {CANARY}")]
    run = await turn(lines("tap e1"), task=f"Do it {CANARY}", reply=observation(elements=rows))
    assert run.code == 0
    assert CANARY not in repr(run.spans.rows) and CANARY not in caplog.text
    assert CANARY not in "\n".join(run.err)


@pytest.mark.asyncio
async def test_exception_mid_turn_prints_a_fixed_line_and_leaks_nothing(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    session = new_session()

    async def boom(act: Any) -> Any:
        raise RuntimeError(f"failed while holding {CANARY} and the prompt")

    session.submit = boom  # type: ignore[method-assign]
    run = await turn(lines("tap e1"), task=f"Do it {CANARY}", session=session)
    assert run.code == 11 and run.err == [text.INTERNAL]
    captured = capsys.readouterr()
    for blob in (caplog.text, captured.err, captured.out, repr(run.spans.rows), "\n".join(run.out)):
        assert CANARY not in blob
    assert session.claims.holder("com.apple.Notes") is None


@pytest.mark.asyncio
async def test_provider_error_text_is_never_printed() -> None:
    from hc.providers.fake import Fail, Text

    # F066: before the first newline, so nothing ran and the fixed discard line is the one form
    run = await turn([Text("tap e1"), Fail(f"upstream said {CANARY}")])
    assert run.code == 11 and CANARY not in run.text()
