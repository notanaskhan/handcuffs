"""F192 D8 (Rev 1 R7) and features.json step 2: the catalog right before the gate. A name the catalog lacks
gets exactly one refresh, then `launch.unknown` with its fixed line and nothing sent; nothing else refreshes;
a stop or a task cancel during the wait makes no decision; another agent's launch never refreshes."""

import asyncio
from typing import Any

import pytest

from hc.core.ids import AgentId
from hc.core.refs import AgentRef
from hc.session import launch_catalog
from hc.session import run_text as text
from unit.session.launch_session_support import (
    CANARY,
    CHROME,
    NOTES_APP,
    PASSWORDS,
    entry,
    launch,
    listed,
    run,
    session_with,
)

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
NOTES_ENTRY = entry("com.apple.Notes", "Notes", 4242)


def acts(link: Any) -> int:
    return sum(1 for m in link.sent if getattr(m, "type", None) == "act")


@pytest.mark.asyncio
async def test_unknown_name_refreshes_once_then_denies() -> None:
    spy = await listed(CHROME, refreshed=(CHROME,))
    session = session_with(spy)
    got = await run(session, 'launch "Notes"')
    assert (spy.current, spy.refresh) == (1, 1) and spy.writes() == 2
    assert any(r["rule_ids"] == ["launch.unknown"] for r in got.events)
    assert '[cli · Notes] No app called "Notes" is installed' in got.out
    assert acts(got.link) == 0 and got.code == 0


@pytest.mark.asyncio
async def test_refresh_finds_it() -> None:  # M6
    spy = await listed(CHROME, refreshed=(CHROME, entry("com.apple.Notes.x", "Quillpad")))
    session = session_with(spy)
    got = await run(session, 'launch "Quillpad"')
    assert spy.refresh == 1
    (record,) = [r for r in got.events if r.get("verb") == "launch"]
    assert record["launch_bundle_id"] == "com.apple.Notes.x" and record["rule_ids"] == []


@pytest.mark.asyncio
async def test_second_unknown_in_the_task_sends_no_request() -> None:
    spy = await listed(CHROME, refreshed=(CHROME,))
    session = session_with(spy)
    assert session.claim_target() is None
    first = await session.submit(launch("Frobnicator"))
    second = await session.submit(launch("Widgetron"))
    assert first.decision.rule_ids == second.decision.rule_ids == ("launch.unknown",)
    assert spy.refresh == 2 and spy.writes() == 2  # F191 caps the refresh at one request per task


@pytest.mark.asyncio
async def test_name_escaped_and_capped() -> None:
    spy = await listed(CHROME, refreshed=(CHROME,))
    session = session_with(spy)
    assert session.claim_target() is None
    long = "Zz" + "q" * 300
    done = await session.submit(launch(long))
    assert done.decision.rule_ids == ("launch.unknown",)
    line = text.launch_unknown("[cli \u00b7 Notes]", long)
    assert line.split('"')[1] == ("Zz" + "q" * 300)[:39] + "\u2026"
    hostile = "\x1b[31mZz" + "q" * 300  # a control character: refused as hidden, its line escaped
    done = await session.submit(launch(hostile))
    assert done.decision.rule_ids == ("launch.lookalike",)
    for make in (text.launch_unknown, text.launch_lookalike):
        shown = make("[cli \u00b7 Notes]", hostile)
        assert "\x1b" not in shown and "\\u001b" in shown and len(shown.split('"')[1]) <= 40


NO_REFRESH = {
    "hidden": "Saf\u200bari",
    "lookalike": "\u0405afari",
    "never": "Passwords",
    "never-in-catalog": "com.apple.Passwords",
    "ambiguous": "Google Chrome",
    "one": "chrome",
}


@pytest.mark.parametrize("case", sorted(NO_REFRESH))
@pytest.mark.asyncio
async def test_no_refresh_for_hidden_lookalike_never_ambiguous_or_one(case: str) -> None:  # M7
    entries = (
        (CHROME, CANARY, PASSWORDS, NOTES_APP) if case == "ambiguous" else (CHROME, PASSWORDS, NOTES_APP)
    )
    spy = await listed(*entries, refreshed=(CHROME,))
    session = session_with(spy)
    assert session.claim_target() is None
    await session.submit(launch(NO_REFRESH[case]))
    assert spy.refresh == 0 and spy.writes() == 1 and spy.current == 1


@pytest.mark.asyncio
async def test_stop_during_refresh(monkeypatch: pytest.MonkeyPatch) -> None:  # M36
    spy = await listed(CHROME)
    session = session_with(spy)
    assert session.claim_target() is None
    decided: list[Any] = []
    real = session.gate.decide

    async def decide(action: Any, ctx: Any) -> Any:
        decided.append(action)
        return await real(action, ctx)

    monkeypatch.setattr(session.gate, "decide", decide)
    real_refresh = spy.rig.apps.refresh

    async def refresh() -> Any:
        session.stop_switch.stop("button")
        return await real_refresh()

    monkeypatch.setattr(spy.rig.apps, "refresh", refresh)
    done = await session.submit(launch("Frobnicator"))
    assert done.event == "denied" and done.decision is None and decided == []
    assert any(line.startswith("denied: deny.stopped") for line in session.printed)  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_stop_during_current(monkeypatch: pytest.MonkeyPatch) -> None:  # M36
    spy = await listed(CHROME)
    session = session_with(spy)
    assert session.claim_target() is None
    real_current = spy.rig.apps.current

    async def current() -> Any:
        got = await real_current()
        session.stop_switch.stop("button")
        return got

    monkeypatch.setattr(spy.rig.apps, "current", current)
    done = await session.submit(launch("chrome"))
    assert done.decision is None and done.event == "denied" and session.ctx.catalog is None


@pytest.mark.asyncio
async def test_other_agent_never_refreshes() -> None:  # M37
    spy = await listed(CHROME, refreshed=(CHROME,))
    session = session_with(spy)
    other = AgentRef(id=AgentId("agt_other"), name="Other")
    got = await launch_catalog.prepare(session, launch("Frobnicator", agent=other))
    assert got is None and (spy.current, spy.refresh) == (0, 0) and session.ctx.catalog is None


@pytest.mark.asyncio
async def test_task_cancel_during_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = await listed(CHROME)
    session = session_with(spy)
    assert session.claim_target() is None
    entered = asyncio.Event()

    async def refresh() -> Any:
        entered.set()
        await asyncio.Event().wait()  # until cancelled

    monkeypatch.setattr(spy.rig.apps, "refresh", refresh)
    task = asyncio.create_task(session.submit(launch("Frobnicator")))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert session.ctx.catalog is None
    assert not any(line.startswith("{") for line in session.printed)  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_without_task_apps_nothing_is_listed() -> None:
    from unit.session.run_support import new_session

    session = new_session()
    assert session.apps is None and session.claim_target() is None
    done = await session.submit(launch("Google Chrome"))
    assert done.decision.rule_ids == ("launch.unknown",) and session.ctx.catalog is None
