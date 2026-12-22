"""F192 § 3.1 rows 5 and 10, § 3.2 row 4: a high-risk launch in armed Live through the production card wiring
(the F183 rig). No or expiry opens nothing; Yes is one ticket whose body carries the exact resolved id, one
act; the record, the ticket and the act carry the agent and the claimed app; the confirmed path never
re-resolves against a newer catalog."""

import asyncio
import dataclasses
import json
from typing import Any

import pytest

from guardrails.action_path_drivers import CONFIRMED, NO, SUBMIT, YES, Case
from hc.core.catalog import AppCatalog
from hc.session import launch_catalog
from hc.session import run_text as text
from unit.session.launch_session_support import CHROME, NOTES_APP, TERMINAL, entry, listed
from unit.session.live_confirm_support import Rec, records
from unit.session.support import HANG

# ADR 0067: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("no_lost_tasks"), pytest.mark.asks_on]
TIMEOUT_S = 30


async def rec_with(
    monkeypatch: pytest.MonkeyPatch, answers: tuple[Any, ...], *entries: dict[str, Any]
) -> Rec:
    rec = Rec(monkeypatch, Case("launch", ('launch "Terminal"',), 0, answers=answers, wired=True))
    spy = await listed(*(entries or (CHROME, TERMINAL, NOTES_APP)))
    spy.install(rec.r.session)
    return rec


def body(act: Any) -> dict[str, Any]:
    return json.loads(act.body.model_dump_json(by_alias=True))


@pytest.mark.parametrize("answer", [NO, b"yes\n"], ids=["no", "other"])
async def test_no_or_expiry_launches_nothing(monkeypatch: pytest.MonkeyPatch, answer: bytes) -> None:
    rec = await rec_with(monkeypatch, (answer,))
    run = await rec.play('launch "Terminal"')
    assert rec.prompts() == 1 and rec.r.log.minted == [] and rec.r.log.built == []
    assert rec.confirmed_calls() == 0 and run.code == text.EXIT_TURN


async def test_expiry_launches_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = await rec_with(monkeypatch, (HANG,))
    task = rec.task('launch "Terminal"')
    await rec.card_up()
    rec.r.clock.advance(TIMEOUT_S)
    run = await task
    assert rec.r.log.minted == [] and rec.r.log.built == [] and run.code == text.EXIT_TURN


async def test_yes_is_one_ticket_with_the_exact_id(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = await rec_with(monkeypatch, (YES,))
    run = await rec.play('launch "Terminal"')
    r = rec.r
    assert [(e, d.event) for e, _, d in r.log.submits] == [(SUBMIT, "held"), (CONFIRMED, "ready")]
    (ticket,) = r.log.minted
    (act,) = r.log.built
    bound = json.loads(ticket.body_bytes)
    assert bound["args"] == {"op": "launch", "bundle_id": "com.apple.Terminal"}
    assert bound["app"]["bundle_id"] == "com.apple.Terminal" and bound["app"]["pid"] is None
    assert act.body.args.bundle_id == act.body.app.bundle_id == "com.apple.Terminal"  # byte-equal (M3)
    assert run.code == text.EXIT_OK


async def test_record_ticket_act_carry_agent_and_app(monkeypatch: pytest.MonkeyPatch) -> None:
    rec = await rec_with(monkeypatch, (YES,))
    run = await rec.play('launch "Terminal"')
    (held,) = [x for x in records(run) if x["event"] == "held"]
    assert held["agent"] == "agt_cli" and held["app"] == "com.apple.Notes"  # the claimed task app
    assert held["launch_bundle_id"] == "com.apple.Terminal"
    (ticket,) = rec.r.log.minted
    (act,) = rec.r.log.built
    assert ticket.agent == act.agent == "agt_cli"


async def test_confirmed_act_uses_the_recorded_body(monkeypatch: pytest.MonkeyPatch) -> None:  # M8
    """While the card is up, a newer snapshot names Terminal under another bundle: the Yes still sends the
    bundle the decision recorded, and the confirmed path never asks for the catalog."""
    later: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    rec = await rec_with(monkeypatch, (later,))
    calls: list[str] = []
    real = launch_catalog.prepare

    async def prepare(session: Any, action: Any) -> Any:
        calls.append(action.verb.value)
        return await real(session, action)

    monkeypatch.setattr(launch_catalog, "prepare", prepare)
    task = rec.task('launch "Terminal"')
    await rec.card_up()
    session = rec.r.session
    newer = AppCatalog.from_result(_listed(entry("com.example.Terminal", "Terminal")))
    session.ctx = dataclasses.replace(session.ctx, catalog=newer)
    later.set_result(YES)
    run = await task
    assert calls == ["launch"]  # the first decision only
    (act,) = rec.r.log.built
    assert act.body.args.bundle_id == "com.apple.Terminal" and run.code in (text.EXIT_OK, text.EXIT_TURN)


def _listed(*entries: dict[str, Any]) -> Any:
    from unit.session.apps_support import answer

    return answer("msg_0061appsreq01", *entries).body
