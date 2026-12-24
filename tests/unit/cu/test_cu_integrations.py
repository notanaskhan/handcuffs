"""integrations (ADR 0085): a calendar / reminders / contacts call end to end on the rig (armed Live, real
gate, real tickets, a fake client): reads and own-event changes just run; a move or delete first runs the
read-only stat and binds its facts into the ticket; an event with other attendees is a send (a card with
the shipped "ask", it runs after the hold with "never_ask"); invites need the app; results come back
fenced. Offline: no calendar or contact store is touched."""

import asyncio
from typing import Any

import pytest

from hc.cu import integration_run, send_hold
from hc.wire.integration import (
    IntegrationContact,
    IntegrationEvent,
    IntegrationOutcome,
    IntegrationReminder,
    IntegrationUndo,
)
from unit.cu.cu_support import FakeCu, play, rig
from unit.cu.test_cu_files import Card

ID = "E1A2:1767016800"


def tool(tool_name: str, n: int = 1, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_{tool_name}_{n}", "name": tool_name, "input": data}


def out(**kw: Any) -> IntegrationOutcome:
    return IntegrationOutcome(**{"events": None, "reminders": None, "contacts": None, "more": None,
                                 "item": None, "undo": None, **kw})  # fmt: skip


def event(
    *, attendees: bool = False, title: str = "Design review", link: str | None = None
) -> IntegrationEvent:
    return IntegrationEvent(id=ID, title=title, start="2026-12-25T15:00", end="2026-12-25T16:00",
                            all_day=False, location=None, calendar="Work", has_attendees=attendees,
                            join_link=link, repeats=False)  # fmt: skip


def sent(run: Any) -> list[dict[str, Any]]:
    got = []
    for m in run.link.of("input"):
        assert m.body.member == "integration" and m.body.app.pid is None
        assert m.body.app.bundle_id == f"integration.{m.body.args.integration.capability}"
        assert m.body.args.files is None and m.body.args.text is None
        got.append(m.body.args.integration.model_dump())
    return got


def results(run: Any) -> list[Any]:
    return [r for c in run.provider.sent[1:] for r in c.results]


MOVE: dict[str, Any] = {
    "action": "move",
    "event_id": ID,
    "start": "2026-12-25T16:00",
    "end": "2026-12-25T17:00",
}


def test_listing_today_just_runs_and_comes_back_fenced() -> None:
    run = rig(FakeCu((tool("calendar", action="list"),)),
              inputs=[("done", None, out(events=[event(attendees=True, link="https://meet.example.com/x")],
                                         more=2))])  # fmt: skip
    asyncio.run(play(run, "what's on my calendar today"))
    ((args),) = sent(run)
    assert (args["capability"], args["op"], args["span"], args["judged"]) == (
        "calendar",
        "list",
        "today",
        None,
    )
    (result,) = results(run)
    assert not result.is_error and "Design review" in result.text and "others invited" in result.text
    assert "join: https://meet.example.com/x" in result.text and "(+2 more)" in result.text
    assert run.session.tag in result.text  # fenced as the user's data


def test_moving_an_own_event_stats_first_then_runs_with_the_facts_bound() -> None:
    undo = IntegrationUndo(op="moved", id=ID, start="2026-12-25T15:00", end="2026-12-25T16:00", event=None)
    run = rig(FakeCu((tool("calendar", **MOVE),)),
              inputs=[("done", None, out(item=event())),
                      ("done", None, out(item=event(), undo=undo))])  # fmt: skip
    card = Card(run.session)
    asyncio.run(play(run, "move my 3pm to 4pm", confirm=card))
    stat, move = sent(run)
    assert (stat["op"], stat["purpose"], stat["id"], stat["judged"]) == ("stat", "move", ID, None)
    assert move["judged"] == {"has_attendees": False, "start": "2026-12-25T15:00", "end": "2026-12-25T16:00",
                              "collection": "Work"}  # fmt: skip
    assert (move["start"], move["end"]) == ("2026-12-25T16:00", "2026-12-25T17:00") and card.asked == 0
    (result,) = results(run)
    assert result.text.startswith("Moved the event:") and run.session.integration_undo == [undo]


def test_moving_an_event_with_attendees_is_a_send_and_asks_with_the_shipped_setting() -> None:
    run = rig(FakeCu((tool("calendar", **MOVE),)), inputs=[("done", None, out(item=event(attendees=True)))])
    card = Card(run.session, b"n\n")
    asyncio.run(play(run, "move my 3pm to 4pm", confirm=card))
    assert [a["op"] for a in sent(run)] == ["stat"] and card.asked == 1
    shown = "\n".join(card.prompter.shown).replace("\n│ ", "")
    assert "Others are invited and will be told." in shown and "calendar move" in shown
    assert "always_confirm.send" in {r for rec in run.records() for r in rec.get("rule_ids", [])}


def test_with_sends_never_ask_the_attendee_move_runs_after_the_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(send_hold, "HOLD_S", 0.05)
    run = rig(FakeCu((tool("calendar", **MOVE),)), never_ask=True,
              inputs=[("done", None, out(item=event(attendees=True))),
                      ("done", None, out(item=event(attendees=True)))])  # fmt: skip
    card = Card(run.session)
    asyncio.run(play(run, "move my 3pm to 4pm", confirm=card))
    _, move = sent(run)
    assert card.asked == 0 and move["judged"]["has_attendees"] is True
    assert any(r.get("event") == "send_hold" for r in run.records())
    (result,) = results(run)
    assert "attendees may be notified" in result.text


def test_a_delete_is_one_event_and_keeps_its_undo_record() -> None:
    gone = event()
    undo = IntegrationUndo(op="deleted", id=ID, start=None, end=None, event=gone)
    run = rig(FakeCu((tool("calendar", action="delete", event_id=ID),)),
              inputs=[("done", None, out(item=gone)), ("done", None, out(undo=undo))])  # fmt: skip
    asyncio.run(play(run, "delete my 3pm"))
    assert [a["op"] for a in sent(run)] == ["stat", "delete"]
    (result,) = results(run)
    assert result.text.startswith("Deleted the event:") and "put back" not in result.text
    assert run.session.integration_undo == [undo]


def test_a_stat_for_another_event_stops_the_change() -> None:
    other = event().model_copy(update={"id": "OTHER:1"})
    run = rig(FakeCu((tool("calendar", action="delete", event_id=ID),)),
              inputs=[("done", None, out(item=other))])  # fmt: skip
    asyncio.run(play(run, "delete my 3pm"))
    assert [a["op"] for a in sent(run)] == ["stat"]
    (result,) = results(run)
    assert result.is_error and result.text.startswith(integration_run.NOT_CHECKED)


def test_invitees_need_the_app_and_post_nothing() -> None:
    run = rig(FakeCu((tool("calendar", action="create", title="Sync", start="2026-12-26T09:00",
                           end="2026-12-26T09:30", invitees=["Sam"]),)))  # fmt: skip
    asyncio.run(play(run, "set up a meeting with Sam tomorrow at 9"))
    assert sent(run) == []
    (result,) = results(run)
    assert result.is_error and "calendar app on screen" in result.text


def test_a_create_and_a_reminder_just_run() -> None:
    run = rig(FakeCu((tool("calendar", action="create", title="Focus time", start="2026-12-26T09:00",
                           end="2026-12-26T11:00"),
                      tool("reminders", 2, action="create", title="Buy milk", due="2026-12-26T18:00"))),
              inputs=[("done", None, out(item=event(title="Focus time"))),
                      ("done", None, out())])  # fmt: skip
    asyncio.run(play(run, "block focus time tomorrow morning and remind me to buy milk"))
    create, reminder = sent(run)
    assert (create["title"], create["judged"]) == ("Focus time", None)
    assert (reminder["capability"], reminder["op"], reminder["due"]) == (
        "reminders",
        "create",
        "2026-12-26T18:00",
    )


def test_contacts_with_several_matches_say_to_ask_the_user() -> None:
    people = [IntegrationContact(name="Sam Lee", emails=["sam@example.com"], phones=[]),
              IntegrationContact(name="Sam Park", emails=[], phones=["+1 555 0100"])]  # fmt: skip
    run = rig(FakeCu((tool("contacts", name="Sam"),)), inputs=[("done", None, out(contacts=people))])
    asyncio.run(play(run, "message Sam"))
    ((args),) = sent(run)
    assert (args["capability"], args["op"], args["name"]) == ("contacts", "resolve", "Sam")
    (result,) = results(run)
    assert "Sam Park" in result.text and integration_run.MORE_PEOPLE in result.text


def test_no_access_reads_as_a_plain_next_step() -> None:
    run = rig(FakeCu((tool("reminders", action="list"),)), inputs=[("refused", "no_access")])
    asyncio.run(play(run, "what's overdue"))
    (result,) = results(run)
    assert result.is_error and result.text.startswith(integration_run.REASONS["no_access"])


def test_nothing_personal_is_printed() -> None:
    run = rig(FakeCu((tool("calendar", action="create", title="Therapy with Dr Who", start="2026-12-26T09:00",
                           end="2026-12-26T10:00", location="12 Secret Lane"),)),
              inputs=[("done", None, out(item=event(title="Therapy with Dr Who")))])  # fmt: skip
    asyncio.run(play(run, "add therapy tomorrow at 9"))
    printed = "\n".join(run.printed + run.out + run.err)
    assert "Therapy" not in printed and "Secret Lane" not in printed and "2026-12-26" not in printed


def test_completing_a_to_do_stats_first_and_binds_its_list() -> None:
    todo = IntegrationReminder(id="R1", title="Buy milk", due="2026-12-25T18:00", list="Home", done=False)
    undo = IntegrationUndo(op="completed", id="R1", start=None, end=None, event=None)
    run = rig(FakeCu((tool("reminders", action="complete", id="R1"),)),
              inputs=[("done", None, out(reminders=[todo])), ("done", None, out(undo=undo))])  # fmt: skip
    asyncio.run(play(run, "tick off buy milk"))
    stat, done = sent(run)
    assert (stat["op"], stat["purpose"], stat["judged"]) == ("stat", "complete", None)
    assert done["judged"] == {"has_attendees": False, "start": "2026-12-25T18:00", "end": None,
                              "collection": "Home"}  # fmt: skip


def test_the_fourth_delete_in_a_task_asks() -> None:
    calls = tuple(tool("calendar", n, action="delete", event_id=ID) for n in range(1, 5))
    inputs: list[Any] = []
    for _ in range(4):
        inputs += [("done", None, out(item=event())), ("done", None, out())]
    run = rig(FakeCu(calls), inputs=inputs)
    card = Card(run.session, b"n\n")
    asyncio.run(play(run, "clear my afternoon", confirm=card))
    assert [a["op"] for a in sent(run)] == ["stat", "delete"] * 3 + ["stat"] and card.asked == 1


def test_a_repeating_event_says_this_occurrence_only_and_never_promises_an_undo() -> None:
    weekly = event().model_copy(update={"repeats": True, "has_attendees": True})
    run = rig(
        FakeCu((tool("calendar", action="delete", event_id=ID),)), inputs=[("done", None, out(item=weekly))]
    )
    card = Card(run.session, b"n\n")
    asyncio.run(play(run, "delete my 3pm", confirm=card))
    shown = "\n".join(card.prompter.shown).replace("\n│ ", "")
    assert "This occurrence only (it repeats)." in shown and "put back" not in shown
