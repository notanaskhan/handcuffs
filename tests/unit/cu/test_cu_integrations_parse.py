"""integrations (ADR 0085): the calendar / reminders / contacts tools' input bounds and their schemas. A bad
input is a fixed-text CuParseError (never the input echoed back)."""

from typing import Any

import pytest

from hc.cu.actions import parse
from hc.cu.errors import CuParseError
from hc.cu.integrations import NEEDS_APP, IntegrationReq, request
from hc.providers.cu_tools import SCHEMAS


def call(name: str, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": "toolu_i", "name": name, "input": data}


def test_calendar_list_defaults_to_today_and_takes_a_named_range_or_times() -> None:
    assert request("calendar", {"action": "list"}) == IntegrationReq("calendar", "list", span="today")
    assert request("calendar", {"action": "list", "range": "this_week"}).span == "this_week"
    got = request("calendar", {"action": "list", "start": "2026-12-25T00:00", "end": "2026-12-28T00:00"})
    assert (got.span, got.start, got.end) == ("range", "2026-12-25T00:00", "2026-12-28T00:00")


@pytest.mark.parametrize("data", [
    {"action": "list", "range": "next_year"},
    {"action": "list", "range": "today", "start": "2026-12-25T00:00", "end": "2026-12-26T00:00"},
    {"action": "list", "start": "2026-12-25T00:00", "end": "2027-02-25T00:00"},  # over 31 days
    {"action": "create", "title": "x", "start": "2026-12-25T16:00", "end": "2026-12-25T15:00"},  # backwards
    {"action": "create", "title": "x", "start": "2026-12-25 16:00", "end": "2026-12-25T17:00"},
    {"action": "create", "title": "x", "start": "2026-02-30T10:00", "end": "2026-02-30T11:00"},  # no such day
    {"action": "create", "title": "a\nb", "start": "2026-12-25T16:00", "end": "2026-12-25T17:00"},
    {"action": "create", "title": "a‮b", "start": "2026-12-25T16:00", "end": "2026-12-25T17:00"},
    {"action": "create", "title": "x" * 201, "start": "2026-12-25T16:00", "end": "2026-12-25T17:00"},
    {"action": "move", "event_id": "E 1", "start": "2026-12-25T16:00", "end": "2026-12-25T17:00"},
    {"action": "delete"},
    {"action": "delete", "event_id": "E1", "title": "extra"},
    {"action": "share", "event_id": "E1"},
])  # fmt: skip
def test_bad_calendar_input_is_refused_with_fixed_text(data: dict[str, Any]) -> None:
    with pytest.raises(CuParseError) as err:
        request("calendar", data)
    assert "a\nb" not in str(err.value) and "E 1" not in str(err.value)


def test_create_keeps_every_field_and_notes_may_have_lines() -> None:
    got = request("calendar", {"action": "create", "title": " Focus time ", "start": "2026-12-26T09:00",
                               "end": "2026-12-26T11:00", "calendar": "Work", "location": "Desk",
                               "notes": "line one\nline two"})  # fmt: skip
    assert got == IntegrationReq("calendar", "create", start="2026-12-26T09:00", end="2026-12-26T11:00",
                                 title="Focus time", collection="Work", location="Desk",
                                 notes="line one\nline two")  # fmt: skip


def test_invitees_need_the_app_and_an_empty_list_is_none() -> None:
    with pytest.raises(CuParseError) as err:
        request("calendar", {"action": "create", "title": "Sync", "start": "2026-12-26T09:00",
                             "end": "2026-12-26T09:30", "invitees": ["sam@example.com"]})  # fmt: skip
    assert str(err.value) == NEEDS_APP
    ok = request("calendar", {"action": "move", "event_id": "E1:9", "start": "2026-12-26T09:00",
                              "end": "2026-12-26T09:30", "invitees": []})  # fmt: skip
    assert ok.op == "move" and ok.id == "E1:9"


def test_reminders_and_contacts() -> None:
    assert request("reminders", {"action": "list"}).span == "today"
    assert request("reminders", {"action": "list", "which": "overdue", "list": "Home"}).collection == "Home"
    got = request("reminders", {"action": "create", "title": "Buy milk", "due": "2026-12-26T09:00"})
    assert (got.title, got.due) == ("Buy milk", "2026-12-26T09:00")
    assert request("reminders", {"action": "complete", "id": "R-1"}).id == "R-1"
    assert request("contacts", {"name": "Sam"}) == IntegrationReq("contacts", "resolve", name="Sam")
    for bad in ({"action": "list", "which": "someday"}, {"action": "create"}, {"action": "complete"}):
        with pytest.raises(CuParseError):
            request("reminders", bad)
    with pytest.raises(CuParseError):
        request("contacts", {"name": ""})


def test_the_tools_parse_as_extras_and_their_schemas_are_strict() -> None:
    cu = parse(call("calendar", action="delete", event_id="E1:1"), 1280, 800)
    assert cu.extra and cu.integration == IntegrationReq("calendar", "delete", id="E1:1") and cu.posts
    by_name = {s["name"]: s for s in SCHEMAS}
    for name in ("calendar", "reminders", "contacts"):
        schema = by_name[name]
        assert schema["strict"] is True and schema["input_schema"]["additionalProperties"] is False
    assert by_name["calendar"]["input_schema"]["properties"]["action"]["enum"] == [
        "list", "create", "move", "delete"]  # fmt: skip
    assert "event_id" in by_name["calendar"]["input_schema"]["properties"]


def test_texts_cover_every_free_text() -> None:
    req = IntegrationReq("calendar", "create", title="t", collection="c", location="l", notes="n")
    assert set(req.texts()) == {"t", "c", "l", "n"}
