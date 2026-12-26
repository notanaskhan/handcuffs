"""Filling a form in one request (docs/engine/plan.md § 5 R2.3): "fill first name Anas, last name Khan,
gender male, date of birth 3 January 1990" -> one step per part, in order, each a gated map action, no planner
turn per field. A part is "<field> <value>" (also "<field>: <value>", "<field> is / to / as <value>"); the
field words are the longest start of the part that names a control on the page (a label, or the name of the
group a set of radios or selects sits in). Each part then runs as its kind of control wants:

- a text field: `choose` (a matching suggestion pressed through the gate), a search box: `type`;
- a dropdown: `choose`; radios named by the group: the radio named by the value, `set on`; a checkbox:
  `set on|off` (yes / no / on / off / tick / untick);
- a date ("3 January 1990"): a date field `choose` with the ISO day (its calendar worked when typing does
  nothing, years by its year select), or the group's day / month / year selects one by one.

The first part that can't be matched or done stops the run with a plain message naming it; nothing after it
runs. Role- and position-based, no site rules; field words are matched in English only.
"""

import datetime as dt
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Final

from hc.core.action import Verb
from hc.cu import form_dates, form_options, map_run, reflex_target, unchanged
from hc.engine import dates, lists, resolve
from hc.session.task_loop import Finish
from hc.wire.map import MapElement, MapResultBody

TOOL: Final = "reflex_fill"
FIELDS: Final = frozenset({"AXTextField", "AXComboBox", "AXTextArea", "AXDateField", "AXPopUpButton",
                           "AXMenuButton", "AXCheckBox", "AXSwitch"})  # fmt: skip
YES: Final = frozenset({"yes", "on", "true", "tick", "ticked", "checked", "check"})
NO: Final = frozenset({"no", "off", "false", "untick", "unticked", "unchecked", "uncheck"})
SEPARATORS: Final = re.compile(r"\s*(?::|=| is | to | as )\s*")
TICKS: Final = {"tick": "yes", "check": "yes", "untick": "no", "uncheck": "no"}

Look = Callable[..., Awaitable[MapResultBody | None]]


@dataclass(frozen=True, slots=True)
class Part:
    field: str
    value: str


def _score(name: str, label: str | None) -> float:
    got = resolve.score(name, label or "") if label else None
    return got[0] if got is not None and got[1] in ("exact", "starts") else 0.0


def _names(snap: MapResultBody) -> list[str | None]:
    return [e.label for e in snap.elements if e.role in FIELDS] + [
        e.near for e in snap.elements if e.role in ("AXRadioButton", "AXPopUpButton")]  # fmt: skip


def split(part: str, snap: MapResultBody) -> Part | None:
    """The part's field words and value: an explicit separator, else the longest leading words that name a
    control (its label) or a group of radios / selects (their `near`), exact before starts-with; else the
    longest trailing words that do ("Business cabin", "window seat": the value said first)."""
    if (m := SEPARATORS.search(part)) is not None and m.start() > 0:
        return Part(part[: m.start()].strip(), part[m.end() :].strip())
    words = part.split()
    names = _names(snap)
    for leading in (True, False):
        best: tuple[float, int] | None = None
        for k in range(len(words) - 1, 0, -1):
            name = " ".join(words[:k] if leading else words[-k:])
            s = max((_score(name, n) for n in names), default=0.0)
            if s > 0 and (best is None or (s, k) > best):
                best = (s, k)
        if best is not None:
            k = best[1]
            if leading:
                return Part(" ".join(words[:k]), " ".join(words[k:]))
            return Part(" ".join(words[-k:]), " ".join(words[:-k]))
    return None


def pieces(part: str, snap: MapResultBody) -> list[str]:
    """One said part holding several fields ("from Dubai to London Heathrow") cut where another field's
    exact name starts, once the words before it hold a field's exact name and a value. "return date to 7
    February" stays whole: "return" alone names no field exactly."""
    names = {lists.norm(n) for n in _names(snap) if n}
    names.discard("")
    words = part.split()
    out: list[str] = []
    start = 0
    for i in range(1, len(words)):
        here = any(lists.norm(" ".join(words[i : i + k])) in names for k in range(1, 5))
        named = any(lists.norm(" ".join(words[start : start + k])) in names for k in range(1, i - start))
        if here and named:
            out.append(" ".join(words[start:i]))
            start = i
    out.append(" ".join(words[start:]))
    return out


def ticked(part: str) -> Part | None:
    """ "tick I agree", "untick the newsletter box": a checkbox named after the verb, set on or off."""
    words = part.split()
    verb = lists.norm(words[0]) if words else ""
    if verb not in TICKS or len(words) < 2:
        return None
    rest = words[1:]
    if lists.norm(rest[0]) in ("the", "a", "an") and len(rest) > 1:
        rest = rest[1:]
    if lists.norm(rest[-1]) in ("box", "checkbox", "option") and len(rest) > 1:
        rest = rest[:-1]
    return Part(" ".join(rest), TICKS[verb])


def control(snap: MapResultBody, name: str) -> MapElement | None:
    """The one field / dropdown / checkbox / date field the name labels (exact, else one starts-with)."""
    pool = [e for e in snap.elements if e.role in FIELDS and e.enabled and not e.sensitive and e.label]
    m = resolve.match(name, pool, view=snap.view, accept=lambda e: True)
    return m.winner


def group(snap: MapResultBody, name: str, role: str) -> list[MapElement]:
    """The controls of `role` whose group (`near`) the name names, in reading order."""
    got = [e for e in snap.elements if e.role == role and e.enabled and not e.sensitive and e.near
           and _score(name, e.near) >= 0.85]  # fmt: skip
    return sorted(got, key=lambda e: (e.y, e.x))


async def run(runner: Any, settings: Any, parts: tuple[str, ...], look: Look) -> Finish:
    done: list[str] = []
    queue = list(parts)
    while queue:
        raw = queue.pop(0)
        snap = await look()
        if snap is None:
            return _stop(raw, "I can't read the page", done)
        if (part := ticked(raw)) is None:
            cut = pieces(raw, snap)
            if len(cut) > 1:  # several fields in one part: each its own step, in order
                queue[:0] = cut
                continue
            part = split(raw, snap)
        if part is None or not part.value:
            return _stop(raw, "I can't find that field on the page", done)
        why = await _one(runner, settings, part, snap, look)
        if why is not None:
            return why if isinstance(why, Finish) else _stop(part.field, why, done)
        done.append(part.field)
    return Finish(Verb.DONE, f"Filled {', '.join(done)}.")


def _stop(field: str, why: str, done: list[str]) -> Finish:
    so_far = f" (filled {', '.join(done)})" if done else ""
    return Finish(Verb.FAIL, f"Stopped at {field}: {why}{so_far}.")


async def _act(runner: Any, snap: MapResultBody, e: MapElement, kind: str, expected: str,
               text: str | None) -> tuple[str | Finish | None, Any]:  # fmt: skip
    """One gated map action: (None when done | a reason | a Finish that ends the task, the outcome)."""
    got = await map_run._act(runner, f"{TOOL}_{runner.state.steps + 1}", None, snap, e, kind, expected, text)
    outcome = getattr(runner.last_sent, "map", None)
    if got.text == unchanged.UNSURE:
        return Finish(Verb.FAIL, unchanged.UNSURE), outcome
    if got.is_error and runner.last_sent is None:  # denied, declined or held by the gate
        return Finish(Verb.FAIL, got.text), outcome
    if outcome is not None and outcome.outcome == "confirmed":
        return None, outcome
    return "it didn't take", outcome


async def _one(
    runner: Any, settings: Any, part: Part, snap: MapResultBody, look: Look
) -> str | Finish | None:
    day = dates.spoken(part.value, reflex_target.today())
    radios = group(snap, part.field, "AXRadioButton")
    e = control(snap, part.field)
    if e is None and radios:
        pick = resolve.match(part.value, radios, accept=lambda x: True).winner
        if pick is None:
            return f"none of its choices is {part.value}"
        return (await _act(runner, snap, pick, "set", "control", "on"))[0]
    if e is None and day is not None:
        selects = group(snap, part.field, "AXPopUpButton")
        if len(selects) == 3:
            return await _three(runner, selects, day, look)
    if e is None:
        return "I can't find that field on the page"
    if e.role in reflex_target.STATES or e.role == "AXSwitch":
        word = lists.norm(part.value)
        state = "on" if word in YES else "off" if word in NO else None
        if state is None:
            return "say yes or no for it"
        return (await _act(runner, snap, e, "set", "control", state))[0]
    if day is not None and e.role in reflex_target.DATES:
        why, outcome = await _act(runner, snap, e, "choose", "control", day.isoformat())
        if why is None or isinstance(why, Finish):
            return why
        if outcome is not None and outcome.outcome == "no_effect" and e.role != "AXDateField":
            got = await form_dates.calendar(runner, e, day, lambda: look(boxes=True))
            return None if got is not None and got.verb is Verb.DONE else "its calendar didn't take the date"
        return why
    if e.role in reflex_target.TYPED and reflex_target.searchy(e):
        return (await _act(runner, snap, e, "type", "text", part.value))[0]
    why, outcome = await _act(runner, snap, e, "choose", "control", part.value)
    if why is not None and not isinstance(why, Finish) and form_options.shown(outcome):
        got = await form_options.press(runner, e, part.value, lambda v: look(text=v))
        return None if got is not None and got.verb is Verb.DONE else (got if got is not None else why)
    return why


async def _three(runner: Any, selects: list[MapElement], day: dt.date, look: Look) -> str | Finish | None:
    """Day, month and year selects: by their names (day / month / year), else day, month, year."""
    by: dict[str, MapElement] = {}
    for e in selects:
        words = set(lists.norm(e.label or "").split())
        for unit in ("day", "month", "year"):
            if unit in words:
                by[unit] = e
    if len(by) != 3:
        by = dict(zip(("day", "month", "year"), selects, strict=True))
    month = dates.MONTHS[day.month - 1].title()
    values = {"day": [str(day.day), f"{day.day:02d}"], "month": [month, month[:3], str(day.month),
              f"{day.month:02d}"], "year": [str(day.year)]}  # fmt: skip
    for unit in ("day", "month", "year"):
        why: str | Finish | None = "it didn't take"
        for value in values[unit]:
            snap = await look()
            want = (by[unit].role, by[unit].label, by[unit].near)
            now = next(
                (x for x in (snap.elements if snap else []) if (x.role, x.label, x.near) == want), None
            )
            if snap is None or now is None:
                return f"its {unit} list is gone"
            why, outcome = await _act(runner, snap, now, "choose", "control", value)
            if why is None or isinstance(why, Finish):
                break
            if form_options.shown(outcome):
                got = await form_options.press(runner, now, value, lambda v: look(text=v))
                why = None if got is not None and got.verb is Verb.DONE else why
                if why is None:
                    break
        if why is not None:
            return why if isinstance(why, Finish) else f"its {unit} wouldn't take {values[unit][0]}"
    return None


__all__ = ["Part", "control", "group", "pieces", "run", "split", "ticked"]
