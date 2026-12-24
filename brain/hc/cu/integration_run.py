"""integrations (ADR 0085): one calendar / reminders / contacts call, end to end, through the same path as
every step (gate, ticket, client checks), with no window opened.

1. An event move or delete first runs the read-only `stat` step (gated as `calendar_read`, ticketed): the
   client reads the event (its title, times, whether others are invited). A missing event ends the call.
2. The operation itself is an `integration` Action carrying those facts (hc.cu.integration_step): the gate
   decides it from the policy table (a change that notifies attendees is a send: it follows the session's send
   setting; the rest just run), then the ticketed `input`; the client re-reads the event right before the
   change (`stale` when the judged facts changed) and its stopped latch.
3. The answer: events, to-dos or contacts fenced as data for the model; for every change the client's undo
   record is kept on the session (newest UNDO_MAX).

The first call to a store may wait on the macOS permission prompt (the client asks only when first needed),
so the answer wait is longer than a pointer step's.
"""

from typing import Any

from hc.core.printable import safe_text
from hc.cu import integration_step
from hc.cu.actions import CuAction
from hc.cu.integration_step import when
from hc.observe.fence import fence
from hc.providers.computer_use import CuResult
from hc.wire.integration import IntegrationEvent, IntegrationOutcome, IntegrationReminder

NEEDS_STAT = frozenset({("calendar", "move"), ("calendar", "delete"), ("reminders", "complete")})
WAIT_S = 60.0  # the answer wait: the first use may show the macOS permission prompt
UNDO_MAX = 200
TEXT_MAX = 120
REASONS = {  # this tool's own reading of the client's refusals (the shared table's not_found is for paths)
    "no_access": ("Not allowed yet: the user hasn't given handcuffs access to this (macOS Privacy & "
                  "Security). Tell the user, or do it on screen in the app instead."),
    "not_found": "Error: no item with that id; list again and use an id from the result.",
    "stale": "Error: it changed since it was checked; nothing was done. List again.",
    "off_limits": "Not done: that calendar or list is read-only. Use another one, or tell the user.",
    "expired": ("Not done: it took too long (a permission prompt or a delay), so nothing was changed. Try "
                "again."),
}  # fmt: skip
NOT_CHECKED = "Error: the event couldn't be checked; nothing was done."
REHEARSED = "Planned only (rehearsal): nothing was done."
EMPTY = IntegrationOutcome(events=None, reminders=None, contacts=None, more=None, item=None, undo=None)
MORE_PEOPLE = "Several people match: ask the user which one they mean (ask_user) before going on."


Facts = tuple[IntegrationEvent | None, IntegrationReminder | None]


async def _step(runner: Any, cu: CuAction, toolset: str | None, shot_id: str, op: str,
                facts: Facts = (None, None),
                ) -> IntegrationOutcome | CuResult | None:  # fmt: skip
    """One gated, ticketed `integration` input; its outcome, the halting result, or None (rehearsal)."""
    assert cu.integration is not None
    deletes = int(getattr(runner.state, "integration_deletes", 0))
    action, view = integration_step.build(
        cu.integration, op, facts[0], shot_id=shot_id, agent=runner.session.agent, app=runner._front(),
        turn=runner.turn, line_no=runner._line(), todo=facts[1], deletes=deletes)  # fmt: skip
    halted = await runner.submit_step(cu, toolset, action, view, wait_s=WAIT_S)
    sent = runner.last_sent
    if halted is not None:
        why = REASONS.get(sent.reason or "") if sent is not None else None
        return CuResult(cu.tool_id, toolset, text=why, is_error=True) if why else halted
    if sent is None:
        return None
    got: IntegrationOutcome | None = sent.integration
    return got if got is not None else EMPTY


async def _stat(runner: Any, cu: CuAction, toolset: str | None, shot_id: str) -> Facts | CuResult:
    """The read-only check before a move, delete or complete: the item the id names, or the halting result."""
    req = cu.integration
    assert req is not None
    checked = await _step(runner, cu, toolset, shot_id, "stat")
    if isinstance(checked, CuResult):
        return checked
    if checked is None:
        return CuResult(cu.tool_id, toolset, text=REHEARSED)
    if req.capability == "reminders":
        todos = checked.reminders or []
        if len(todos) != 1 or todos[0].id != req.id:
            return CuResult(cu.tool_id, toolset, text=NOT_CHECKED, is_error=True)
        return None, todos[0]
    if checked.item is None or checked.item.id != req.id:
        return CuResult(cu.tool_id, toolset, text=NOT_CHECKED, is_error=True)
    return checked.item, None


async def run(runner: Any, cu: CuAction, toolset: str | None, shot_id: str) -> CuResult:
    req = cu.integration
    assert req is not None
    facts: Facts = (None, None)
    if (req.capability, req.op) in NEEDS_STAT:
        stated = await _stat(runner, cu, toolset, shot_id)
        if isinstance(stated, CuResult):
            return stated
        facts = stated
    got = await _step(runner, cu, toolset, shot_id, req.op, facts)
    if isinstance(got, CuResult):
        return got
    if got is None:
        return CuResult(cu.tool_id, toolset, text=REHEARSED)
    if req.op == "delete":  # security pass: the task's deletes past DELETES_FREE ask
        runner.state.integration_deletes = int(getattr(runner.state, "integration_deletes", 0)) + 1
    if got.undo is not None:  # the session's, so a later "undo that" can use it (not built yet)
        undo = runner.session.integration_undo
        undo.append(got.undo)
        del undo[:-UNDO_MAX]
    return CuResult(
        cu.tool_id, toolset, text=answer(req.capability, req.op, got, facts[0], runner.session.tag)
    )


def _t(text: str | None) -> str:
    return safe_text(text or "", TEXT_MAX)


def _event_line(e: IntegrationEvent) -> str:
    times = f"{when(e.start)[:10]} all day" if e.all_day else f"{when(e.start)}-{e.end[11:]}"
    if not e.all_day and e.start[:10] != e.end[:10]:
        times = f"{when(e.start)} to {when(e.end)}"
    parts = [f"[{e.id}] {_t(e.title)}", times]
    parts += [p for p in (_t(e.calendar), _t(e.location)) if p]
    if e.has_attendees:
        parts.append("others invited")
    if e.repeats:
        parts.append("repeats")
    if e.join_link:
        parts.append(f"join: {_t(e.join_link)}")
    return " | ".join(parts)


def _listing(lines: list[str], more: int | None, empty: str, head: str, tag: str) -> str:
    if more:
        lines.append(f"(+{more} more)")
    if not lines:
        return empty
    return head + "\n" + fence("integration", "\n".join(lines), tag=tag)


def answer(
    capability: str, op: str, got: IntegrationOutcome, event: IntegrationEvent | None, tag: str
) -> str:
    """The model's text for a done step; every title, place and name the client reported is fenced as data."""
    if capability == "calendar" and op == "list":
        lines = [_event_line(e) for e in got.events or ()]
        return _listing(lines, got.more, "No events in that time.", "Events (local time):", tag)
    if capability == "reminders" and op == "list":
        lines = [f"[{r.id}] {_t(r.title)}" + (f" | due {when(r.due)}" if r.due else "")
                 + (f" | {_t(r.list)}" if r.list else "") for r in got.reminders or ()]  # fmt: skip
        return _listing(lines, got.more, "No to-dos there.", "To-dos:", tag)
    if capability == "contacts":
        people = got.contacts or []
        lines = [f"{_t(c.name)} | emails: {', '.join(_t(m) for m in c.emails) or 'none'} | phones: "
                 f"{', '.join(_t(p) for p in c.phones) or 'none'}" for c in people]  # fmt: skip
        found = _listing(lines, None, "No contact matches that name.", "Matches:", tag)
        return found + MORE_PEOPLE if len(people) > 1 else found
    if op == "complete":
        return "Marked the to-do done."
    if op == "create" and capability == "reminders":
        return "Added the to-do."
    item = got.item or event
    said = "\n" + fence("integration", _event_line(item), tag=tag) if item is not None else ""
    told = " Its attendees may be notified." if event is not None and event.has_attendees else ""
    if item is not None and item.repeats and op in ("move", "delete"):
        told = " Only this occurrence of the repeating event changed." + told
    if op == "create":
        return "Added the event:" + said
    if op == "move":
        return "Moved the event:" + said + told
    return "Deleted the event:" + said + told
