"""F063 `undo_last` (docs/sprints/F063.md § 0.1, § 4, Rev 2 V1/V3/V4/V15): one undo of the agent's newest
change, end to end on an armed Live rig with the real Gate, Dispatcher, tickets and ActSender.

Test steps: 1 (an act with a ticket restores the old text, verified) and 2 (the user edited it: refused with
an explanation, no act).
"""

import asyncio
from dataclasses import replace
from typing import Any

import pytest

from hc.act import undo
from hc.act.journal import APPLIED, UNCERTAIN, UNDONE
from hc.session import run_text as text
from hc.session import undo_step
from hc.session import undo_text as ut
from hc.wire.observe import ObservationBody
from unit.act.journal_support import CANARY, FP, leaks, make_act
from unit.session.run_support import element, observation
from unit.session.step_support import NO_REPLY, ROWS
from unit.session.undo_support import (
    AGENT,
    BEFORE,
    field,
    io_for,
    journal,
    lines,
    status,
    typed,
    undo_rig,
)
from unit.session.undo_support import undo as run_undo

pytestmark = pytest.mark.asyncio
WHO = text.who("cli", "Notes")


def acts(run: Any) -> list[Any]:
    return run.link.act_messages()


# --- test step 1 --------------------------------------------------------------------------------------------


async def test_an_applied_insert_is_taken_back_through_the_gate_and_verified() -> None:
    run = undo_rig(BEFORE + "more")
    typed(run, "more", 4)
    result = await run_undo(run)
    assert result == undo_step.UndoResult(ut.UNDONE, sent=True)
    [act] = acts(run)
    assert act.body.args.model_dump() == {"op": "replace_range", "text": "", "location": 4, "length": 4,
                                          "expect": "more"}  # fmt: skip
    assert act.body.target is not None and act.body.target.ref == "e7" and act.body.live is True
    assert len(act.body.ticket) == 64 and act.body.decision_id and act.body.app.pid == 4242
    assert run.link.types() == ["observe", "observe", "act"]  # the undo's observe, then the step re-observe
    assert status(run) == UNDONE
    assert f"{WHO} undone: removed the 4 characters it typed" in lines(run)
    record = [r for r in run.records() if r.get("action_id") == act.body.action_id and "journal" in r]
    assert record and record[-1]["journal"] == APPLIED  # the undo's own entry (Rev 2 V3, item 13)


async def test_undo_is_lifo_and_then_there_is_nothing_left() -> None:
    run = undo_rig(BEFORE + "moreeggs")
    typed(run, "more", 4, "act_a")
    typed(run, "eggs", 8, "act_b")
    assert (await run_undo(run)).cause == ut.UNDONE
    assert acts(run)[-1].body.args.location == 8
    # the client removed "eggs"; a newer gen than every observation the first undo saw
    run.link.reply = observation(elements=[*ROWS, field(BEFORE + "more")], gen=141)
    assert (await run_undo(run)).cause == ut.UNDONE
    assert acts(run)[-1].body.args.location == 4
    assert (status(run, "act_a"), status(run, "act_b")) == (UNDONE, UNDONE)
    before = len(acts(run))
    assert await run_undo(run) == undo_step.UndoResult(undo.NOTHING, sent=False)
    assert len(acts(run)) == before and lines(run)[-1].startswith(f"{WHO} nothing to undo")


# --- test step 2 --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", [BEFORE + "mXre", "mmilkmore", ""])
async def test_a_user_edit_seen_in_the_observation_refuses_with_no_act(value: str) -> None:
    run = undo_rig(value)
    typed(run, "more", 4)
    assert await run_undo(run) == undo_step.UndoResult(undo.CHANGED, sent=False)
    assert acts(run) == [] and run.link.types() == ["observe"]
    assert status(run) == APPLIED
    assert lines(run)[-1] == f"{WHO} can't undo: the text it typed has changed since, so it was left as it is"


async def test_the_client_expect_check_refusal_is_the_same_explanation() -> None:
    run = undo_rig(None, results=[("refused", "stale")])  # value unknown: the client decides
    typed(run, "more", 4)
    assert await run_undo(run) == undo_step.UndoResult(undo.CHANGED, sent=True)
    assert status(run) == APPLIED and len(acts(run)) == 1
    assert lines(run)[-1].endswith("has changed since, so it was left as it is")


# --- re-verify ----------------------------------------------------------------------------------------------


async def test_another_process_is_app_changed() -> None:
    run = undo_rig()
    typed(run, "more", 4, pid=999)
    assert (await run_undo(run)).cause == undo.APP_CHANGED and acts(run) == []
    assert lines(run)[-1] == f"{WHO} can't undo: the app was closed or restarted since it typed"


async def test_a_missing_field_is_field_gone() -> None:
    run = undo_rig(rows=list(ROWS))
    typed(run, "more", 4)
    assert (await run_undo(run)).cause == undo.FIELD_GONE and acts(run) == []


async def test_an_unreachable_app_is_refused_before_anything_else() -> None:
    def off(i: int, body: ObservationBody) -> ObservationBody:
        return body.model_copy(update={"reach": "minimized", "elements": [], "window": None})

    run = undo_rig(change=off)
    typed(run, "more", 4)
    assert (await run_undo(run)).cause == undo.UNREACHABLE and acts(run) == []
    assert lines(run)[-1] == f"{WHO} can't undo: the app isn't on screen"


async def test_the_field_is_found_in_a_full_table() -> None:
    """Rev 2 V15 (T28): every ref is shown, so the field's ref is never `deny.unknown_ref`."""
    filler = [element(f"e{n}", "AXButton", f"B{n}") for n in range(100, 499)]
    run = undo_rig(rows=[*filler, field(BEFORE + "more", ref="e999")])
    typed(run, "more", 4)
    assert (await run_undo(run)).cause == ut.UNDONE and len(acts(run)) == 1


# --- outcomes (Rev 2 V3, T11/T25) ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("result", "act_us", "cause", "after"),
    [
        (("failed", "unsupported"), None, ut.NOT_DONE, APPLIED),  # before any write (Rev 2 V7: no act_us)
        (("failed", "stale"), None, ut.NOT_DONE, APPLIED),  # the re-read after the range write
        (("failed", "timeout"), None, ut.NOT_DONE, APPLIED),  # the range write timed out
        (("refused", "focus_changed"), None, ut.NOT_DONE, APPLIED),
        (("failed", "no_effect"), 1200, ut.MAYBE, UNCERTAIN),  # after the text write: may have changed
        (("failed", "mismatch"), 1200, ut.MAYBE, UNCERTAIN),
        (("unverifiable", None), 1200, ut.MAYBE, UNCERTAIN),
        (NO_REPLY, None, ut.MAYBE, UNCERTAIN),
    ],
)
async def test_the_target_settles_from_the_undo_acts_effect(result: tuple[str, str | None],
                                                          act_us: int | None,
                                                          cause: str, after: str) -> None:  # fmt: skip
    run = undo_rig(results=[result])
    run.link.act_us[0] = act_us
    typed(run, "more", 4)
    assert (await run_undo(run)).cause == cause
    assert status(run) == after
    if after == UNCERTAIN:
        assert await run_undo(run) == undo_step.UndoResult(undo.UNSURE, sent=False) and len(acts(run)) == 1


async def test_a_gate_deny_sends_nothing() -> None:
    run = undo_rig()
    typed(run, "more", 4)
    run.session.ctx = replace(run.session.ctx, labels=replace(run.session.ctx.labels, types=False))
    assert await run_undo(run) == undo_step.UndoResult(ut.NOT_DONE, sent=False)
    assert acts(run) == [] and status(run) == APPLIED and run.denied_rules()


async def test_a_held_decision_never_asks_and_sends_nothing() -> None:
    """Rev 2 V1 (T22): a field label the gate can't read (a bidi control: F187's unreadable facts tap) makes the
    gate want a card; undo never shows one. (Before F187 an unknown UI language did; F187 made that just run.)"""
    bidi = element("e7", "AXTextArea", None, flags=("enabled", "editable", "focused"), value=BEFORE + "more",
                   fp=FP, near="Notes \u202ebody")  # fmt: skip
    run = undo_rig(rows=[*ROWS, bidi])
    typed(run, "more", 4)
    assert await run_undo(run) == undo_step.UndoResult(ut.ASKS, sent=False)
    assert acts(run) == [] and status(run) == APPLIED and not run.session.held
    assert lines(run)[-1] == (f"{WHO} not undone: the safety check wants to ask first, and undo never asks; "
                              "nothing was changed")  # fmt: skip


async def test_rehearsal_sends_nothing() -> None:
    run = undo_rig(live=False)
    typed(run, "more", 4)
    assert (await run_undo(run)).sent is False and acts(run) == [] and status(run) == APPLIED


# --- re-check before submit (Rev 2 V4, T26) -----------------------------------------------------------------


async def test_keys_recorded_during_the_observe_block_the_undo() -> None:
    holder: dict[str, Any] = {}

    def block(i: int, body: ObservationBody) -> ObservationBody:
        if i == 0:
            journal(holder["run"]).record(make_act(op="keys", action_id="act_k", agent=AGENT), 1)
        return body

    run = undo_rig(change=block)
    holder["run"] = run
    typed(run, "more", 4)
    assert await run_undo(run) == undo_step.UndoResult(undo.BLOCKED_CAUSE, sent=False)
    assert acts(run) == []
    assert lines(run)[-1] == (f"{WHO} can't undo: keys were pressed in the app after it typed, so the text "
                              "may "
                              "not be its own")  # fmt: skip


async def test_a_newer_change_during_the_observe_is_moved_on() -> None:
    holder: dict[str, Any] = {}

    def newer(i: int, body: ObservationBody) -> ObservationBody:
        if i == 0:
            typed(holder["run"], "x", 8, "act_newer")
        return body

    run = undo_rig(change=newer)
    holder["run"] = run
    typed(run, "more", 4)
    assert await run_undo(run) == undo_step.UndoResult(undo.MOVED_ON, sent=False)
    assert acts(run) == [] and status(run) == APPLIED


# --- stop, cancel, errors (I8, Rev 2 V3, T12/T24) -----------------------------------------------------------


async def test_a_stop_before_the_undo_observes_nothing() -> None:
    run = undo_rig()
    typed(run, "more", 4)
    run.session.stop_switch.stop("gesture")
    result = await run_undo(run)
    assert result.sent is False and run.link.sent == [] and status(run) == APPLIED


async def test_a_cancel_after_the_write_leaves_the_target_uncertain() -> None:
    run = undo_rig(results=[NO_REPLY])
    typed(run, "more", 4)
    task = asyncio.ensure_future(undo_step.undo_last(run.session, io_for(run), grace_s=0.2))
    for _ in range(200):
        await asyncio.sleep(0)
        if acts(run):
            break
    assert acts(run)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert status(run) == UNCERTAIN
    assert "result: stopped; it may have acted before the stop" in run.printed
    assert run.session.holds_target() is False


async def test_a_raising_send_after_the_write_started_leaves_the_target_uncertain() -> None:
    run = undo_rig()
    typed(run, "more", 4)
    real = run.link.send

    async def send(message: Any) -> None:
        if getattr(message, "type", None) == "act":
            run.link.sent.append(message)
            raise OSError("pipe closed")
        await real(message)

    run.session.acts._send = send  # type: ignore[union-attr]
    result = await run_undo(run)
    assert result.cause == ut.MAYBE and status(run) == UNCERTAIN


# --- claims, cursor, privacy (T13/T14) ----------------------------------------------------------------------


async def test_the_claim_is_released_and_the_turn_ended() -> None:
    run = undo_rig()
    typed(run, "more", 4)
    await run_undo(run)
    assert run.session.holds_target() is False and run.session.resolver.knows("e7") is False


async def test_the_typed_text_never_reaches_a_line_or_a_span() -> None:
    units = len(CANARY.encode("utf-16-le", "surrogatepass")) // 2
    run = undo_rig(BEFORE + CANARY)
    typed(run, CANARY, 4)
    result = await run_undo(run)
    assert result.cause == ut.UNDONE and acts(run)[0].body.args.length == units
    for line in run.printed:
        assert leaks(line) == [], line
    assert leaks(repr(run.spans.rows)) == []
    assert f"{WHO} undone: removed the {len(CANARY)} characters it typed" in lines(run)
