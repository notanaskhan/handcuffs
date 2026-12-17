"""F090: `Session.on_input_started()` (push-to-talk down, or the user starts typing) warms the planner's
connection, and the decisions' one when routed, before the transcript is final; the session's end closes
the pool. Fake input events; the only socket is the in-process Unix-socket server under the temp dir."""

import asyncio
from pathlib import Path

import pytest

from hc.core.clock import FakeClock
from hc.providers.pool import ClientPool
from hc.session.session import Session, build_session
from hc.session.stop import StopSwitch
from unit.providers.pool_helpers import LMSTUDIO, router, sse_reply, table, text_of
from unit.providers.uds_server import Reply, Seen, UDSServer
from unit.session.run_support import NOTES, Spans


def session_with(pool: ClientPool | None) -> Session:
    built = build_session(target=NOTES, self_bundle_ids=frozenset(), emit=lambda _s: None, tickets=None,
                          stop=StopSwitch(), clock=FakeClock(), ui_language="en", pool=pool)  # fmt: skip
    assert isinstance(built, Session)
    return built


async def fake_input(session: Session, order: list[str], provider: object) -> str:
    """A fake push-to-talk utterance: down, two partial transcripts, the final one, then the turn."""
    session.on_input_started()  # PTT down
    order.append("ptt_down")
    for _ in range(2):
        await asyncio.sleep(0.05)  # partial transcripts arrive while the user speaks
        order.append("partial")
    order.append("final")
    return await text_of(provider)


@pytest.mark.asyncio
async def test_ptt_down_warms_before_the_transcript_is_final(short_tmp: Path) -> None:
    order: list[str] = []

    def respond(seen: Seen) -> Reply:
        order.append(seen.method)
        return sse_reply(seen)

    async with UDSServer(short_tmp / "s", respond) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        session = session_with(pool)
        assert await fake_input(session, order, provider) == "hi"
        await session.aclose()
    assert order.index("HEAD") < order.index("final") < order.index("POST")
    assert order[0] == "ptt_down"
    assert server.accepts == 1  # the turn reused the warmed connection


@pytest.mark.asyncio
async def test_a_failing_warm_leaves_the_turn_unaffected(short_tmp: Path) -> None:
    def respond(seen: Seen) -> Reply:
        return Reply(drop=True) if seen.method == "HEAD" else sse_reply(seen)

    async with UDSServer(short_tmp / "s", respond) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        session = session_with(pool)
        assert await fake_input(session, [], provider) == "hi"
        await session.aclose()
    assert server.methods() == ["HEAD", "POST"]


@pytest.mark.asyncio
async def test_routed_decisions_are_warmed_too_and_twice_down_warms_once(short_tmp: Path) -> None:
    async with UDSServer(short_tmp / "s", sse_reply) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        router(pool, decisions=table("lmstudio", LMSTUDIO))
        session = session_with(pool)
        spans = Spans()
        session.on_input_started(spans)
        session.on_input_started(spans)  # a second PTT-down while the first warm is in flight
        await asyncio.sleep(0.2)
        await session.aclose()
    assert server.methods() == ["HEAD", "HEAD"] and server.accepts == 2
    assert [(r["span"], r["agent"], r["app"], r["outcome"]) for r in spans.rows] == [
        ("warm", session.agent.id, "com.apple.Notes", "ok")
    ] * 2


@pytest.mark.asyncio
async def test_session_end_closes_the_pool(short_tmp: Path) -> None:
    never = asyncio.Event()

    def respond(seen: Seen) -> Reply:
        return Reply(404, hold=never)

    async with UDSServer(short_tmp / "s", respond) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        router(pool)
        session = session_with(pool)
        session.on_input_started()
        await asyncio.sleep(0.05)
        await session.aclose()
        await session.aclose()  # idempotent
        assert pool.closed and all(c.is_closed for c in pool.clients())
        session.on_input_started()  # after the end: nothing, no error
    assert server.methods() == ["HEAD"]


@pytest.mark.asyncio
async def test_without_a_pool_input_start_is_a_no_op() -> None:
    session = session_with(None)
    session.on_input_started()
    await session.aclose()
