"""integrations (ADR 0085, docs/general-agent.md § 5): the `calendar`, `reminders` and `contacts` custom
tools' input as a typed, bounds-checked `IntegrationReq`. One interface per capability; the client's provider
(the Mac's own calendar, reminders and contacts stores) sits behind it, so no window opens.

- calendar: `list {range: today | tomorrow | this_week, or start + end}`, `create {title, start, end,
  calendar?, location?, notes?}`, `move {event_id, start, end}`, `delete {event_id}` (one event, never bulk).
  `invitees` is refused with a fixed "needs the app" text: the store can't invite people, so that request
  takes the on-screen route.
- reminders: `list {which: today | overdue | all, list?}`, `create {title, due?, list?}`, `complete {id}`.
- contacts: `resolve {name}` (read-only: up to 5 matches).

Times are the Mac's local wall-clock minutes, "YYYY-MM-DDTHH:MM". A bad input is CuParseError with fixed
text (never the input echoed back).
"""

import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from hc.cu.errors import CuParseError

TOOLS = ("calendar", "reminders", "contacts")
RANGES = ("today", "tomorrow", "this_week")
WHICH = ("today", "overdue", "all")
LINE_MAX, NOTES_MAX, ID_MAX, NAME_MAX = 200, 2000, 300, 100
LIST_DAYS_MAX = 31  # a list's range
EVENT_DAYS_MAX = 14  # one event's length
MINUTE = "%Y-%m-%dT%H:%M"
NEEDS_APP = ("Not done: this route can't invite people to an event. Create or change the event in the "
             "calendar app on screen and add the invitees there.")  # fmt: skip
# The keys each action takes (besides `action`): (required, optional)
_SHAPES: dict[str, dict[str, tuple[frozenset[str], frozenset[str]]]] = {
    "calendar": {
        "list": (frozenset(), frozenset({"range", "start", "end"})),
        "create": (frozenset({"title", "start", "end"}), frozenset({"calendar", "location", "notes",
                                                                    "invitees"})),
        "move": (frozenset({"event_id", "start", "end"}), frozenset({"invitees"})),
        "delete": (frozenset({"event_id"}), frozenset()),
    },
    "reminders": {
        "list": (frozenset(), frozenset({"which", "list"})),
        "create": (frozenset({"title"}), frozenset({"due", "list"})),
        "complete": (frozenset({"id"}), frozenset()),
    },
    "contacts": {"resolve": (frozenset({"name"}), frozenset())},
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class IntegrationReq:
    capability: str  # calendar | reminders | contacts
    op: str  # list | create | move | delete | complete | resolve
    span: str | None = None  # list: today | tomorrow | this_week | overdue | all | range
    start: str | None = None
    end: str | None = None
    id: str | None = None
    title: str | None = None
    collection: str | None = None  # the calendar or reminders list, by name
    location: str | None = None
    notes: str | None = None
    due: str | None = None
    name: str | None = None

    def texts(self) -> tuple[str, ...]:
        """Every free text it carries (the fence-tag check reads them all)."""
        return tuple(t for t in (self.title, self.collection, self.location, self.notes, self.name, self.id)
                     if t)  # fmt: skip


def _visible(text: str, *, lines: bool = False) -> bool:
    """No control or format characters (bidi overrides, zero-width); line breaks only where `lines`."""
    return all(unicodedata.category(c)[0] != "C" or (lines and c == "\n") for c in text)


def _line(value: Any, field: str, limit: int = LINE_MAX) -> str:
    if type(value) is not str or not value.strip() or len(value) > limit or not _visible(value):
        raise CuParseError(f"Error: {field} must be one line of at most {limit} characters.")
    return value.strip()


def _notes(value: Any) -> str:
    if (
        type(value) is not str
        or not value.strip()
        or len(value) > NOTES_MAX
        or not _visible(value, lines=True)
    ):
        raise CuParseError(f"Error: notes must be plain text of at most {NOTES_MAX} characters.")
    return value


def _id(value: Any, field: str) -> str:
    if type(value) is not str or not 1 <= len(value) <= ID_MAX or not all("!" <= c <= "~" for c in value):
        raise CuParseError(f"Error: {field} must be an id from a list result.")
    return value


def minute(value: Any, field: str) -> datetime:
    """A local wall-clock minute "YYYY-MM-DDTHH:MM" (a real date and time)."""
    try:
        if type(value) is not str or len(value) != 16:
            raise ValueError
        return datetime.strptime(value, MINUTE)
    except ValueError:
        raise CuParseError(f"Error: {field} must be a local time like 2026-12-25T15:00.") from None


def _times(data: dict[str, Any], days: int) -> tuple[str, str]:
    start, end = minute(data.get("start"), "start"), minute(data.get("end"), "end")
    if end <= start:
        raise CuParseError("Error: end must be after start.")
    if end - start > timedelta(days=days):
        raise CuParseError(f"Error: start to end may span at most {days} days.")
    return start.strftime(MINUTE), end.strftime(MINUTE)


def _shape(capability: str, data: dict[str, Any]) -> str:
    shapes = _SHAPES[capability]
    action = data.get("action", "resolve" if capability == "contacts" else None)
    if type(action) is not str or action not in shapes:
        raise CuParseError("Error: action must be one of " + ", ".join(shapes) + ".")
    required, optional = shapes[action]
    keys = set(data) - {"action"}
    if not required <= keys or keys - required - optional:
        raise CuParseError(f"Error: {action} takes " + ", ".join(sorted(required | optional)) + ".")
    if data.get("invitees"):  # an empty list is no invitees
        raise CuParseError(NEEDS_APP)
    return action


def _calendar(op: str, data: dict[str, Any]) -> IntegrationReq:
    if op == "list":
        span = data.get("range")
        if "start" in data or "end" in data:
            if span is not None:
                raise CuParseError("Error: give range or start and end, not both.")
            start, end = _times(data, LIST_DAYS_MAX)
            return IntegrationReq("calendar", op, span="range", start=start, end=end)
        span = "today" if span is None else span
        if span not in RANGES:
            raise CuParseError("Error: range must be today, tomorrow or this_week.")
        return IntegrationReq("calendar", op, span=span)
    if op == "create":
        start, end = _times(data, EVENT_DAYS_MAX)
        return IntegrationReq(
            "calendar", op, start=start, end=end, title=_line(data["title"], "title"),
            collection=_line(data["calendar"], "calendar", NAME_MAX) if "calendar" in data else None,
            location=_line(data["location"], "location") if "location" in data else None,
            notes=_notes(data["notes"]) if "notes" in data else None)  # fmt: skip
    if op == "move":
        start, end = _times(data, EVENT_DAYS_MAX)
        return IntegrationReq("calendar", op, start=start, end=end, id=_id(data["event_id"], "event_id"))
    return IntegrationReq("calendar", op, id=_id(data["event_id"], "event_id"))


def _reminders(op: str, data: dict[str, Any]) -> IntegrationReq:
    collection = _line(data["list"], "list", NAME_MAX) if "list" in data else None
    if op == "list":
        which = data.get("which", "today")
        if which not in WHICH:
            raise CuParseError("Error: which must be today, overdue or all.")
        return IntegrationReq("reminders", op, span=which, collection=collection)
    if op == "create":
        due = minute(data["due"], "due").strftime(MINUTE) if "due" in data else None
        return IntegrationReq("reminders", op, title=_line(data["title"], "title"), due=due,
                              collection=collection)  # fmt: skip
    return IntegrationReq("reminders", op, id=_id(data["id"], "id"))


def request(capability: str, data: dict[str, Any]) -> IntegrationReq:
    if capability not in _SHAPES:
        raise CuParseError("Error: unknown tool.")
    op = _shape(capability, data)
    if capability == "calendar":
        return _calendar(op, data)
    if capability == "reminders":
        return _reminders(op, data)
    return IntegrationReq("contacts", op, name=_line(data["name"], "name", NAME_MAX))


__all__ = ["NEEDS_APP", "TOOLS", "IntegrationReq", "minute", "request"]
