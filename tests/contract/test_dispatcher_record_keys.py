"""F180 (contract § 1.2, Rev 2 R3): the progress feed reads the records that the dispatcher and
Session._refuse emit. Both producers' key sets are pinned here, so a renamed or added key turns this red
instead of the feed going silent (M18, M30)."""

import json

import pytest

from hc.app.progress import BASE_KEYS, LAUNCH_KEYS
from hc.core.action import Verb
from unit.act.test_dispatcher import action_for, ctx, harness, run
from unit.session.run_support import action
from unit.session.test_session_submit import ready


def records(lines: list[str]) -> list[dict[str, object]]:
    return [json.loads(line) for line in lines if line.startswith("{")]


@pytest.mark.parametrize("line", ["tap e1", 'put e3 "Groceries" at end', "tap e9", 'say "hi"', "wait 300"])
def test_dispatcher_records_have_the_base_keys(line: str) -> None:
    d, lines = harness()
    run(d, action_for(line), ctx())
    assert [set(r) for r in records(lines)] == [set(BASE_KEYS)]


def test_dispatcher_launch_records_add_one_key() -> None:
    d, lines = harness()
    run(d, action_for('launch "Safari"'), ctx())
    assert [set(r) for r in records(lines)] == [set(LAUNCH_KEYS)]


@pytest.mark.asyncio
async def test_session_refuse_records_have_the_base_keys() -> None:
    lines: list[str] = []
    session = ready(lines)
    await session.submit(action(Verb.TAP, "e99"))  # unknown ref → Session._refuse
    session.halt()
    await session.submit(action(Verb.TAP, "e1"))  # stopped → Session._refuse_stopped
    got = records(lines)
    assert len(got) == 2 and all(set(r) == set(BASE_KEYS) for r in got)
