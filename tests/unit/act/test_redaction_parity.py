"""Batch B sitting 3: TextEdit's `denied:` line showed the typed text while FixtureApp's denied lines hid it.

Not two rules: every dispatcher line (planned, held, acting, denied) redacts typed text by the decision's rule
ids alone (`_redacting`). FixtureApp's language read unknown, which adds `always_confirm.non_english_field`, a
redacting rule; TextEdit is English, so its pre-undo deny had none. These tests pin that the denied line
follows exactly the rule the other lines follow, for the same action and context.
F063 removed the pre-undo guard, so the Live deny here is a stop that lands while the gate decides (the
dispatcher's `hc.stopped`-style deny keeps the decision's other rule ids, exactly like any deny).
"""

import asyncio
import dataclasses
import json

import pytest

from hc.act.dispatcher import Dispatcher
from hc.safety.gate import Gate, Mode
from hc.safety.stopped import STOPPED
from hc.safety.stages import default_stages
from unit.act.test_dispatcher import action_for, ctx

TEXT = "f062canaryQZ"
PUT = f'put e3 "{TEXT}" at end'


def lines_for(mode: Mode, language: str | None) -> list[str]:
    lines: list[str] = []
    stop = mode is Mode.LIVE  # F063: Live is denied by a stop seen right after the decision
    dispatcher = Dispatcher(Gate(default_stages()), emit=lines.append, stopped=lambda: stop)
    asyncio.run(dispatcher.dispatch(action_for(PUT), dataclasses.replace(ctx(mode), ui_language=language)))
    return lines


def shows_text(lines: list[str]) -> bool:
    human, record = lines[0], json.loads(lines[1])
    assert (TEXT in human) == (record["args"]["text"] == TEXT), "the human line and its record agree"
    return TEXT in human


@pytest.mark.parametrize("language", ["en", None, "fr"])
def test_the_live_denied_line_redacts_exactly_like_the_rehearsal_planned_line(language: str | None) -> None:
    denied = lines_for(Mode.LIVE, language)  # F063: a Live put denied by a stop (the pre-undo guard is gone)
    planned = lines_for(Mode.REHEARSAL, language)
    assert denied[0].startswith(f"denied: {STOPPED}") and planned[0].startswith("planned: ")
    assert shows_text(denied) == shows_text(planned)
    assert shows_text(denied) is (language == "en")  # unknown or non-English UI: non_english_field redacts
