"""F053 feature steps 1-4 and the Rev 3 brain obligations, on an armed Live `hc run` turn (bf_support).

Step 1: off_stage, toggle off -> gate allow, disclosure printed before the client sees `bring_forward`,
`bring_forward` span with focus_change=true. Step 2: toggle on -> the card first. Step 3: Rehearsal ->
"would bring Notes forward", nothing sent. Step 4: the counter. Plus: one bring-forward per task, a re-observe
after it, `bring_back` at every turn end, home_bundle_id going nowhere, the post-card re-check (E12).
"""

import asyncio
import json
from typing import Any

import pytest

from hc.act.bring_forward import BRING_WAIT_MS
from hc.cli.out_hold import OutputHold
from hc.session import run_text as text
from hc.session.confirm import ConfirmQueue
from hc.session.live_confirm import LiveConfirm
from hc.session.stop import StopSwitch
from unit.session.bf_support import HOME_CANARY, BfLink, back, done, live_session, run
from unit.session.support import FakeAsyncClock, ScriptedPrompter

# ADR 0067: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.asks_on]
WOULD = "would bring Notes forward until this task is done"


def write_line(stream: Any, line: str) -> None:
    stream.write(line + "\n")


def card(session: Any, answers: list[object]) -> tuple[LiveConfirm, ScriptedPrompter]:
    prompter = ScriptedPrompter(answers)
    queue = ConfirmQueue(prompter, clock=FakeAsyncClock())
    confirm = LiveConfirm(queue, session, armed=session._dispatcher.armed_now, out=OutputHold(write_line),
                          clock=FakeAsyncClock())  # fmt: skip
    return confirm, prompter


# --- step 1 -----------------------------------------------------------------------------------------------


async def test_off_stage_toggle_off_allows_and_discloses() -> None:
    link = BfLink(["off_stage", "ok"])
    result = await run(link, "tap e1")
    assert result.code == text.EXIT_OK, result.text()
    assert link.types()[:2] == ["observe", "bring_forward"] and link.types()[2] == "observe"
    bf = link.of("bring_forward")[0]
    assert bf.body.hold is True and bf.body.wait_ms == BRING_WAIT_MS and bf.agent == "agt_cli"
    disclosure = next(i for i, line in enumerate(result.out) if line.startswith("bringing Notes forward"))
    assert (
        "touching the keyboard or mouse ends the task after the current step" in result.out[disclosure]
    )  # L4
    spans = result.span_rows("bring_forward")
    assert len(spans) == 1 and spans[0]["focus_change"] is True and spans[0]["outcome"] == "ok"
    assert spans[0]["app"] == "com.apple.Notes"
    allowed = [e for e in result.events if e.get("verb") == "bring_forward" and e.get("event") == "acting"]
    assert allowed and allowed[0]["outcome"] == "allow"


async def test_disclosure_comes_before_the_write() -> None:
    order: list[str] = []
    link = BfLink(["off_stage", "ok"])
    session, printed, _ = live_session(link=link)
    real_send = link.send

    async def send(message: Any) -> None:
        if getattr(message, "type", None) == "bring_forward":
            order.append("write" if any(p.startswith("bringing Notes forward") for p in printed) else "early")
        await real_send(message)

    link.send = send  # type: ignore[method-assign]
    link.sender._send = send  # type: ignore[union-attr]
    await run(link, "tap e1", session=session, printed=printed)
    assert order == ["write"]


async def test_turn_end_restores_home() -> None:
    link = BfLink(["off_stage", "ok"])
    result = await run(link, "tap e1")
    assert link.types()[-1] == "bring_back"
    assert link.of("bring_back")[0].body.action_id == link.of("bring_forward")[0].body.action_id
    assert any(line.startswith("your app is back in front") for line in result.out)
    back_spans = result.span_rows("bring_back")
    assert len(back_spans) == 1 and back_spans[0]["focus_change"] is True and back_spans[0]["outcome"] == "ok"
    record = next(e for e in result.events if e.get("event") == "bring_back_result")
    assert record["status"] == "restored" and type(record["held_ms"]) is float


# --- step 2 -----------------------------------------------------------------------------------------------


async def test_toggle_on_card_first() -> None:
    link = BfLink(["off_stage", "off_stage", "ok"])
    session, printed, _ = live_session(link=link, ask_first=True)
    confirm, prompter = card(session, [b"y\n"])
    result = await run(link, "tap e1", session=session, printed=printed, confirm=confirm)
    assert len(prompter.shown) == 1 and "bring forward" in prompter.shown[0]
    assert link.types()[:3] == ["observe", "observe", "bring_forward"]  # the card, then its re-check
    assert result.code == text.EXIT_OK, result.text()


@pytest.mark.parametrize("answer", [b"n\n", b"maybe\n"])
async def test_toggle_on_no_sends_nothing(answer: bytes) -> None:
    link = BfLink(["off_stage", "ok"])
    session, printed, _ = live_session(link=link, ask_first=True)
    confirm, _ = card(session, [answer])
    result = await run(link, "tap e1", session=session, printed=printed, confirm=confirm)
    assert "bring_forward" not in link.types() and "bring_back" not in link.types()
    assert result.code == 4 and text.BF_DECLINED.format(app="Notes") in result.text()


async def test_toggle_on_yes_reach_ok_skips_bring() -> None:
    link = BfLink(["off_stage", "ok", "ok"])
    session, printed, _ = live_session(link=link, ask_first=True)
    confirm, _ = card(session, [b"y\n"])
    result = await run(link, "tap e1", session=session, printed=printed, confirm=confirm)
    assert "bring_forward" not in link.types() and "bring_back" not in link.types()
    assert result.code == text.EXIT_OK, result.text()


async def test_toggle_on_yes_other_pid_refused() -> None:
    link = BfLink(["off_stage", "off_stage"], pids=[4242, 777])
    session, printed, _ = live_session(link=link, ask_first=True)
    confirm, _ = card(session, [b"y\n"])
    result = await run(link, "tap e1", session=session, printed=printed, confirm=confirm)
    assert "bring_forward" not in link.types() and result.code == text.EXIT_TURN


async def test_toggle_on_yes_still_not_showing_goes_on() -> None:
    """reach-any (ADR 0070): the post-card re-check says minimized (still not showing): the bring-forward goes
    on (the client un-minimizes it), it isn't refused."""
    link = BfLink(["off_stage", "minimized"])
    session, printed, _ = live_session(link=link, ask_first=True)
    confirm, _ = card(session, [b"y\n"])
    await run(link, "tap e1", session=session, printed=printed, confirm=confirm)
    assert link.types().count("bring_forward") == 1


# --- step 3 -----------------------------------------------------------------------------------------------


async def test_rehearsal_prints_would_bring_and_sends_nothing() -> None:
    link = BfLink(["off_stage"])
    result = await run(link, "tap e1", live=False)
    assert link.types() == ["observe"]
    assert any(line.startswith("planned:") and WOULD in line and "(would do)" in line for line in result.out)
    assert result.code == 4


async def test_unarmed_live_sends_nothing() -> None:
    link = BfLink(["off_stage"])
    session, printed, _ = live_session(link=link)
    session._dispatcher._armed = lambda: False  # Live mode, but the arm was lost: held
    session._live = lambda: True
    result = await run(link, "tap e1", session=session, printed=printed)
    assert link.types() == ["observe"]
    assert "held: live input needs gate tickets (F037)  [cli · Notes] bring_forward" in result.out
    assert result.code == 4


# --- step 4 -----------------------------------------------------------------------------------------------


async def test_counter_counts_focus_changes_only() -> None:
    link = BfLink(["off_stage", "ok"])
    result = await run(link, "tap e1")
    assert result.session.focus.count.get(result.session.agent.id, "com.apple.Notes") == 1
    assert any("brought forward: 1" in line for line in result.out)
    refused = BfLink(["off_stage"], bring=lambda m: done(m.body.action_id, "refused", reason="unreachable",
                                                         return_us=None))  # fmt: skip
    again = await run(refused, "tap e1")
    assert again.session.focus.count.total() == 0 and not any("brought forward" in line for line in again.out)


# --- one per task, never fights the user --------------------------------------------------------------------


async def test_at_most_one_per_turn() -> None:
    link = BfLink(["off_stage", "off_stage"])
    result = await run(link, "tap e1")
    assert link.types().count("bring_forward") == 1 and result.code == 4


async def test_focus_changed_is_not_retried() -> None:
    def switched(m: Any) -> Any:
        return done(m.body.action_id, "refused", reason="focus_changed", return_us=0)

    link = BfLink(["off_stage", "off_stage"], bring=switched)
    result = await run(link, "tap e1")
    assert link.types().count("bring_forward") == 1 and result.code == 4
    assert text.BF_USER_SWITCHED.format(app="Notes") in result.text()


async def test_mid_turn_off_stage_never_brings_forward() -> None:
    link = BfLink(["ok", "off_stage"])  # the turn's observe is ok; the step observe says off_stage
    result = await run(link, "tap e1")
    assert "bring_forward" not in link.types() and result.code == 4


async def test_no_verified_pid_no_decision() -> None:
    link = BfLink(["off_stage"], pids=[None])
    result = await run(link, "tap e1")
    assert link.types() == ["observe"] and result.code == 4
    assert not any(e.get("verb") == "bring_forward" for e in result.events)


# --- bring_back at every turn end ---------------------------------------------------------------------------


@pytest.mark.parametrize(("script", "kw", "code"), [
    (("tap e1",), {}, 0),
    (("tap e1",), {"act_status": "failed"}, 11),
    (("tap e9",), {}, 11),  # unknown ref: the session refuses the line (exit 11 path via replan or deny)
])  # fmt: skip
async def test_turn_end_sends_bring_back(script: tuple[str, ...], kw: dict[str, Any], code: int) -> None:
    link = BfLink(["off_stage", "ok"], **kw)
    result = await run(link, *script)
    assert link.types().count("bring_back") == 1, result.text()


async def test_turn_end_after_still_off_stage_sends_bring_back() -> None:
    link = BfLink(["off_stage", "off_stage"])
    result = await run(link, "tap e1")
    assert result.code == 4 and link.types().count("bring_back") == 1


async def test_no_hold_no_bring_back() -> None:
    for link in (BfLink(["ok"]), BfLink(["off_stage"], bring=lambda m: done(m.body.action_id, "timeout",
                                                                          return_us=None))):  # fmt: skip
        await run(link, "tap e1")
        assert "bring_back" not in link.types()


async def test_stopped_turn_sends_bring_back() -> None:
    switch = StopSwitch()
    link = BfLink(["off_stage", "ok"], act_status="verified")
    session, printed, _ = live_session(link=link, stop=switch)
    real = link.send

    async def send(message: Any) -> None:
        await real(message)
        if getattr(message, "type", None) == "act":
            switch.stop("button")

    link.send = send  # type: ignore[method-assign]
    link.sender._send = send  # type: ignore[union-attr]
    result = await run(link, "tap e1", "tap e1", session=session, printed=printed)
    assert result.code == 15 and link.types().count("bring_back") == 1


async def test_bring_back_no_answer_line() -> None:
    link = BfLink(["off_stage", "ok"], bring_back=lambda m: None)
    result = await run(link, "tap e1", limit_s=20)
    assert text.BF_BACK_NO_ANSWER.format(app="Notes") in result.text()


async def test_left_alone_line() -> None:
    link = BfLink(["off_stage", "ok"], bring_back=lambda m: back(m.body.action_id, "left_alone",
                                                                 reason="user_moved"))  # fmt: skip
    result = await run(link, "tap e1")
    assert any(line.startswith("left you where you are") for line in result.out)
    assert result.span_rows("bring_back")[0]["focus_change"] is False


async def test_takeover_ends_turn_exit_11_and_leaves_alone() -> None:
    link = BfLink(["off_stage", "ok"], act_status="refused",
                  bring_back=lambda m: back(m.body.action_id, "left_alone", reason="user_moved"))  # fmt: skip
    result = await run(link, "tap e1", "tap e1")
    # web-act: the refused act (focus_changed) gets one fresh look; a second one ends: never fight the user
    assert result.code == text.EXIT_TURN and 1 <= link.types().count("act") <= 2
    assert link.types()[-1] == "bring_back"


# --- privacy ------------------------------------------------------------------------------------------------


async def test_home_bundle_id_goes_nowhere() -> None:
    link = BfLink(["off_stage", "ok"])
    result = await run(link, "tap e1")
    assert result.provider.prompts, "the planner was asked"
    blob = result.text() + repr(result.spans.rows) + json.dumps(result.events)
    assert HOME_CANARY not in blob and HOME_CANARY not in "".join(result.provider.prompts)


async def test_private_run_observe_with_private_app_first() -> None:
    link = BfLink(["off_stage", "ok"])
    await run(link, "tap e1", private=True)
    first = link.sent[0]
    assert first.type == "observe" and first.body.private_app == "com.apple.Notes"
    assert link.types().index("bring_forward") > 0


async def test_release_send_survives_cancel() -> None:
    gate = asyncio.Event()
    link = BfLink(["off_stage", "ok"])
    session, printed, _ = live_session(link=link)
    real = link.send

    async def send(message: Any) -> None:
        if getattr(message, "type", None) == "bring_back":
            gate.set()
            await asyncio.sleep(0.01)
        await real(message)

    link.send = send  # type: ignore[method-assign]
    link.sender._send = send  # type: ignore[union-attr]
    task = asyncio.create_task(run(link, "tap e1", session=session, printed=printed))
    await gate.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert link.types().count("bring_back") == 1


# --- security review L5b: a confirm card after a bring-forward -----------------------------------------


async def test_card_after_bring_releases_first_and_yes_brings_back_through_the_gate() -> None:
    """The hold ends before the card (the user answers in their own app, never a takeover); after `y` a fresh
    gated bring_forward (its own decision and ticket) puts the app back in front, then the act goes on."""
    link = BfLink(["off_stage", "ok", "ok", "off_stage", "ok"])
    session, printed, _ = live_session(link=link)
    confirm, prompter = card(session, [b"y\n"])
    result = await run(link, "keys cmd+q", session=session, printed=printed, confirm=confirm)
    types = link.types()
    assert len(prompter.shown) == 1
    first_back = types.index("bring_back")
    assert types.count("bring_forward") == 2 and types.index("bring_forward") < first_back
    assert first_back < len(types) - 1 - types[::-1].index("bring_forward")  # the re-bring comes after
    assert "act" in types and types.index("act") > first_back
    assert result.code == text.EXIT_OK, result.text()
    bfs = link.of("bring_forward")
    assert bfs[0].body.decision_id != bfs[1].body.decision_id and bfs[0].body.ticket != bfs[1].body.ticket
    assert types[-1] == "bring_back"


async def test_card_after_bring_no_restores_home_and_sends_nothing_else() -> None:
    link = BfLink(["off_stage", "ok", "ok"])
    session, printed, _ = live_session(link=link)
    confirm, _ = card(session, [b"n\n"])
    result = await run(link, "keys cmd+q", session=session, printed=printed, confirm=confirm)
    types = link.types()
    assert types.count("bring_forward") == 1 and types.count("bring_back") == 1 and "act" not in types
    back_line = next(i for i, line in enumerate(result.out) if line.startswith("your app is back in front"))
    declined = next(i for i, line in enumerate(result.out) if " declined: " in line)
    assert back_line < declined  # home came back before the card was answered
    assert result.code == text.EXIT_TURN


async def test_card_after_bring_yes_refuses_clearly_when_it_cannot_come_back() -> None:
    link = BfLink(["off_stage", "ok", "ok", "minimized"])
    session, printed, _ = live_session(link=link)
    confirm, _ = card(session, [b"y\n"])
    result = await run(link, "keys cmd+q", session=session, printed=printed, confirm=confirm)
    # reach-any: the re-bring's re-check (minimized) no longer refuses before sending: the re-bring is sent
    assert link.types().count("bring_forward") == 2 and "act" not in link.types()
    assert result.code == 4  # the confirmed act's re-check still says minimized: its line, nothing acted
    assert "Notes's window is minimized." in result.text()


# --- fix-f053-activation (C0): macOS dropped the activation request ----------------------------------------


async def test_an_activation_that_never_landed_says_what_to_do() -> None:
    """Batch B 2026-12-18: `failed` with no reason (the request was accepted, the app never came forward) is
    an actionable line, never `(unknown)`; with return_us null it is no focus change and isn't counted."""
    never = BfLink(["off_stage"], bring=lambda m: done(m.body.action_id, "failed", return_us=None))
    result = await run(never, "tap e1")
    assert result.code == 4
    assert text.bf_line(text.BF_NOT_ACTIVATED, "Notes") in result.text()
    assert "(unknown)" not in result.text()
    assert "click Notes once, then run again" in result.text()
    assert result.session.focus.count.total() == 0
    span = result.span_rows("bring_forward")[0]
    assert span["outcome"] == "failed" and span["focus_change"] is False


async def test_a_failed_bring_with_a_reason_keeps_its_reason() -> None:
    link = BfLink(["off_stage"], bring=lambda m: done(m.body.action_id, "refused", reason="secure_field",
                                                       return_us=None))  # fmt: skip
    result = await run(link, "tap e1")
    assert text.bf_line(text.BF_REFUSED, "Notes", "secure_field") in result.text()
