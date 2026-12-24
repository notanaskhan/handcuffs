"""integrations (ADR 0085, protocol v1.22): the `integration` input member's args (`input.args.integration`)
and its answer (`input_result.integration`). Background work without opening a window (docs/general-agent.md §
5): one interface per capability (calendar, reminders, contacts); the client's provider (EventKit, Contacts)
sits behind it. Times are the Mac's local wall-clock minutes ("YYYY-MM-DDTHH:MM"). Every title, location,
name, email and phone number is the user's own data: never logged (repr off), fenced before any prompt.
"""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from hc.wire.common import Wire

Capability = Literal["calendar", "reminders", "contacts"]
IntegrationOp = Literal["stat", "list", "create", "move", "delete", "complete", "resolve"]
Span = Literal["today", "tomorrow", "this_week", "overdue", "all", "range"]
Minute = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$")]
# An opaque client id (EventKit's identifier plus, for an event, its occurrence): printable ASCII
ItemId = Annotated[str, StringConstraints(pattern=r"^[!-~]{1,300}$")]
OneLine = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")]
Notes = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
Text200 = Annotated[str, StringConstraints(max_length=200)]
JoinLink = Annotated[str, StringConstraints(max_length=500, pattern=r"^https://[!-~]+$")]


class IntegrationJudged(Wire):
    """The read-only stat's facts the gate judged for an event move or delete; the client re-reads the event
    right before the change and refuses `stale` when any differs."""

    has_attendees: bool  # others are notified: attendees, or an organizer who isn't the user
    start: Minute | None  # an event's times; a to-do's due (end None)
    end: Minute | None
    collection: Annotated[Text200 | None, Field(repr=False)]  # the calendar or reminders list it is in


class IntegrationArgs(Wire):
    capability: Capability
    op: IntegrationOp
    purpose: Literal["move", "delete", "complete"] | None  # a stat's: the change it checks for
    span: Span | None  # list: today | tomorrow | this_week (calendar); today | overdue | all (reminders)
    start: Minute | None  # list span `range`, create, move: the new start
    end: Minute | None
    id: ItemId | None  # move, delete, complete, stat
    title: Annotated[OneLine | None, Field(repr=False)]
    collection: Annotated[OneLine | None, Field(repr=False)]  # the calendar or reminders list by name
    location: Annotated[OneLine | None, Field(repr=False)]
    notes: Annotated[Notes | None, Field(repr=False)]
    due: Minute | None
    name: Annotated[OneLine | None, Field(repr=False)]  # contacts resolve
    judged: IntegrationJudged | None


class IntegrationEvent(Wire):
    id: ItemId
    title: Annotated[Text200, Field(repr=False)]
    start: Minute
    end: Minute
    all_day: bool
    location: Annotated[Text200 | None, Field(repr=False)]
    calendar: Annotated[Text200 | None, Field(repr=False)]
    has_attendees: bool
    join_link: Annotated[JoinLink | None, Field(repr=False)]  # an https URL in the url, location or notes
    repeats: bool  # one occurrence of a repeating event (a change touches this occurrence only)


class IntegrationReminder(Wire):
    id: ItemId
    title: Annotated[Text200, Field(repr=False)]
    due: Minute | None
    list: Annotated[Text200 | None, Field(repr=False)]
    done: bool


class IntegrationContact(Wire):
    name: Annotated[Text200, Field(repr=False)]
    emails: Annotated[
        list[Annotated[str, StringConstraints(max_length=254)]], Field(max_length=5, repr=False)
    ]
    phones: Annotated[list[Annotated[str, StringConstraints(max_length=40)]], Field(max_length=5, repr=False)]


class IntegrationUndo(Wire):
    """One undo record: created (id), moved (id, the times before), deleted (the event as it was),
    completed (id)."""

    op: Literal["created", "moved", "deleted", "completed"]
    id: ItemId
    start: Minute | None
    end: Minute | None
    event: Annotated[IntegrationEvent | None, Field(repr=False)]


class IntegrationOutcome(Wire):
    events: Annotated[Annotated[list[IntegrationEvent], Field(max_length=50)] | None, Field(repr=False)]
    reminders: Annotated[
        Annotated[list[IntegrationReminder], Field(max_length=100)] | None, Field(repr=False)
    ]
    contacts: Annotated[Annotated[list[IntegrationContact], Field(max_length=5)] | None, Field(repr=False)]
    more: Annotated[int, Field(ge=0, le=100000)] | None  # list: items past the cap
    item: Annotated[IntegrationEvent | None, Field(repr=False)]  # stat: the event; create / move: the result
    undo: Annotated[IntegrationUndo | None, Field(repr=False)]


__all__ = ["IntegrationArgs", "IntegrationContact", "IntegrationEvent", "IntegrationJudged",
           "IntegrationOutcome", "IntegrationReminder", "IntegrationUndo"]  # fmt: skip
