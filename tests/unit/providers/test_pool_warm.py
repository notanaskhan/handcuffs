"""F090 rev 2 items 5, 6 and 9: `warm(job)` is one shared in-flight HEAD per client, with no key, no body
read and no redirects; a turn waits briefly for it; a warm failure or timeout never touches the turn."""

import asyncio
import logging
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.providers import pool as pool_mod
from hc.providers.pool import ClientPool
from hc.telemetry.timing import SPANS, TimingLog
from unit.providers.pool_helpers import (
    AGENT,
    APP,
    LMSTUDIO,
    LOCAL_FAKE_KEY,
    OLLAMA_KEY_ENV,
    Spans,
    router,
    sse_reply,
    table,
    text_of,
    until,
)
from unit.providers.uds_server import Reply, Seen, UDSServer

KEY_HEADERS = {"authorization", "x-api-key", "x-goog-api-key", "proxy-authorization", "cookie"}


def held_head(
    release: asyncio.Event | None = None, delay_s: float = 0.0, status: int = 404, **kw: Any
) -> Any:
    def respond(seen: Seen) -> Reply:
        if seen.method == "HEAD":
            return Reply(status, hold=release, delay_s=delay_s, **kw)
        return sse_reply(seen)

    return respond


@pytest.mark.asyncio
async def test_two_input_starts_share_one_warm(short_tmp: Path) -> None:
    async with UDSServer(short_tmp / "s", held_head(delay_s=0.1)) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        router(pool)
        first = pool.warm("planner", agent=AGENT, app=APP)
        second = pool.warm("planner", agent=AGENT, app=APP)
        assert first is not None and first is second
        await first
        await pool.aclose()
    assert server.methods() == ["HEAD"] and server.accepts == 1


@pytest.mark.asyncio
async def test_warm_in_flight_then_a_turn_opens_exactly_one_connection(short_tmp: Path) -> None:
    async with UDSServer(short_tmp / "s", held_head(delay_s=0.15)) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        task = pool.warm("planner", agent=AGENT, app=APP)
        assert task is not None and not task.done()
        assert await text_of(provider) == "hi"  # starts while the HEAD is still in flight
        assert task.done()
        await pool.aclose()
    assert server.methods() == ["HEAD", "POST"] and server.accepts == 1


@pytest.mark.asyncio
async def test_warm_then_five_turns_still_one_connection(short_tmp: Path) -> None:
    async with UDSServer(short_tmp / "s", sse_reply) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        await pool.warm("planner", agent=AGENT, app=APP)  # type: ignore[misc]
        for _ in range(5):
            assert await text_of(provider) == "hi"
        await pool.aclose()
    assert server.accepts == 1 and server.methods() == ["HEAD"] + ["POST"] * 5


@pytest.mark.asyncio
async def test_a_failed_warm_does_not_affect_the_turn(short_tmp: Path) -> None:
    async with UDSServer(short_tmp / "s", held_head(drop=True)) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        spans = Spans()
        task = pool.warm("planner", agent=AGENT, app=APP, timing=spans)
        assert task is not None
        assert await task is None  # swallowed, never raised
        assert await text_of(provider) == "hi"
        await pool.aclose()
    assert [row["outcome"] for row in spans.rows] == ["error"]


@pytest.mark.timing
@pytest.mark.asyncio
async def test_a_warm_timeout_does_not_hold_the_turn(
    short_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pool_mod, "WARM_TIMEOUT_S", 0.6)
    never = asyncio.Event()
    async with UDSServer(short_tmp / "s", held_head(never)) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool).provider_for("planner")
        spans = Spans()
        task = pool.warm("planner", agent=AGENT, app=APP, timing=spans)
        assert task is not None
        loop = asyncio.get_running_loop()
        start = loop.time()
        assert await text_of(provider) == "hi"  # waits at most TURN_WAIT_S, then its own connection
        assert loop.time() - start < pool_mod.TURN_WAIT_S + 0.3
        assert await task is None
        await pool.aclose()
    assert [row["outcome"] for row in spans.rows] == ["timeout"]
    assert server.accepts == 2


@pytest.mark.asyncio
async def test_warm_is_a_keyless_head_to_the_root_without_redirects(
    short_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(OLLAMA_KEY_ENV, LOCAL_FAKE_KEY)
    redirect = {"location": "http://elsewhere.example.test/steal"}
    # A real 307: a client that followed it would send a second HEAD (the uds transport reaches this same
    # server whatever the Location host), so following is visible in `server.methods()`.
    async with UDSServer(short_tmp / "s", held_head(status=307, headers=redirect)) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        provider = router(pool, table(send_key_locally=True)).provider_for("planner")
        await pool.warm("planner", agent=AGENT, app=APP)  # type: ignore[misc]
        assert await text_of(provider) == "hi"
        await pool.aclose()
    head, post = server.seen
    assert (head.method, head.path, head.body) == ("HEAD", "/", b"")
    assert not KEY_HEADERS & set(head.headers)
    assert LOCAL_FAKE_KEY not in repr(head.headers)
    assert head.headers.get("accept-encoding") == "identity"
    assert post.headers["authorization"] == f"Bearer {LOCAL_FAKE_KEY}"  # the turn still carries its key
    assert server.methods() == ["HEAD", "POST"]  # the 307 on HEAD was never followed


@pytest.mark.asyncio
async def test_warm_logs_one_fixed_line_without_url_or_host(
    short_tmp: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="hc")
    async with UDSServer(short_tmp / "s", held_head(drop=True)) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        router(pool)
        await pool.warm("planner", agent=AGENT, app=APP)  # type: ignore[misc]
        await pool.aclose()
    mine = [r for r in caplog.records if r.name.startswith("hc.providers")]
    assert [r.getMessage() for r in mine] == [pool_mod.WARM_FAILED.format(outcome="error")]
    for text in (caplog.text, *(r.getMessage() for r in mine)):
        for hidden in ("localhost", "11434", "/v1", str(short_tmp), "http"):
            assert hidden not in text, hidden


@pytest.mark.asyncio
async def test_warm_span_has_outcome_agent_and_app_only(short_tmp: Path, tmp_path: Path) -> None:
    assert "warm" in SPANS
    async with UDSServer(short_tmp / "s", sse_reply) as server:
        clock = FakeClock()
        pool = ClientPool(clock=clock, _uds=str(server.path))
        router(pool)
        spans = Spans()
        await pool.warm("planner", agent=AGENT, app=APP, timing=spans)  # type: ignore[misc]
        clock.advance(int(pool_mod.WARM_FRESH_S * 1e9))  # past the fresh window: a second warm runs
        log = TimingLog(tmp_path / "logs", FakeClock())
        await pool.warm("planner", agent=AGENT, app=APP, timing=log)  # type: ignore[misc]
        log.close()
        await pool.aclose()
    assert len(spans.rows) == 1
    row = spans.rows[0]
    assert set(row) == {"agent", "span", "ms", "app", "outcome"}
    assert (row["agent"], row["span"], row["app"], row["outcome"]) == (AGENT, "warm", APP, "ok")
    written = next((tmp_path / "logs").glob("timing-*.jsonl")).read_text()
    assert '"span":"warm"' in written and "localhost" not in written


@pytest.mark.asyncio
async def test_warm_takes_a_job_never_a_provider(short_tmp: Path) -> None:
    pool = ClientPool(clock=FakeClock(), _uds=str(short_tmp / "s"))
    router(pool)
    for bad in ("ollama", "anthropic", "stt", "", None):
        with pytest.raises(ValueError):
            pool.warm(bad, agent=AGENT, app=APP)  # type: ignore[arg-type]
    assert pool.warm("decisions", agent=AGENT, app=APP) is None  # not routed: nothing to warm
    await pool.aclose()


@pytest.mark.asyncio
async def test_planner_and_decisions_on_different_hosts_warm_separately(short_tmp: Path) -> None:
    async with UDSServer(short_tmp / "s", sse_reply) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        router(pool, decisions=table("lmstudio", LMSTUDIO))
        tasks = [pool.warm(job, agent=AGENT, app=APP) for job in ("planner", "decisions")]
        assert tasks[0] is not tasks[1]
        await asyncio.gather(*tasks)  # type: ignore[arg-type]
        await pool.aclose()
    assert server.methods() == ["HEAD", "HEAD"] and server.accepts == 2


@pytest.mark.asyncio
async def test_session_end_cancels_an_in_flight_warm(short_tmp: Path) -> None:
    never = asyncio.Event()
    async with UDSServer(short_tmp / "s", held_head(never)) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        router(pool)
        spans = Spans()
        task = pool.warm("planner", agent=AGENT, app=APP, timing=spans)
        assert task is not None
        await until(lambda: len(server.seen) == 1)
        await pool.aclose()
        assert task.done() and all(c.is_closed for c in pool.clients())
        assert pool.warm("planner", agent=AGENT, app=APP) is None  # closed: no new warm
        never.set()  # the held server side now answers into a closed connection and sees it gone
        await until(lambda: server.open == 0)
    assert [row["outcome"] for row in spans.rows] == ["cancelled"]


@pytest.mark.asyncio
async def test_aclose_cancels_and_awaits_warms_before_closing_clients(short_tmp: Path) -> None:
    """Rev 2 item 8 order: every in-flight warm is cancelled and finished before any client is closed."""
    never = asyncio.Event()
    async with UDSServer(short_tmp / "s", held_head(never)) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        router(pool)
        task = pool.warm("planner", agent=AGENT, app=APP)
        assert task is not None
        await until(lambda: len(server.seen) == 1)
        order: list[str] = []
        for client in pool.clients():
            real = client.aclose

            async def spy(real: Any = real) -> None:
                order.append(f"client.aclose(warm done={task.done()}, cancelled={task.cancelled()})")
                await real()

            client.aclose = spy  # type: ignore[method-assign]
        await pool.aclose()
        never.set()
        await until(lambda: server.open == 0)
    assert order == ["client.aclose(warm done=True, cancelled=True)"]


@pytest.mark.asyncio
async def test_a_fresh_ok_warm_is_not_repeated(short_tmp: Path) -> None:
    """speed (ADR 0069): the relay warms at the speech pause; the task's own warm a moment later is skipped,
    so the first turn never waits for a second HEAD. After WARM_FRESH_S, or after a failed warm, it runs."""
    async with UDSServer(short_tmp / "s", held_head()) as server:
        clock = FakeClock()
        pool = ClientPool(clock=clock, _uds=str(server.path))
        router(pool)
        first = pool.warm("planner", agent=AGENT, app=APP)
        assert first is not None
        await first
        assert pool.warm("planner", agent=AGENT, app=APP) is None
        clock.advance(int(pool_mod.WARM_FRESH_S * 1e9) - 1)
        assert pool.warm("planner", agent=AGENT, app=APP) is None
        clock.advance(1)
        again = pool.warm("planner", agent=AGENT, app=APP)
        assert again is not None
        await again
        await pool.aclose()
    assert server.methods() == ["HEAD", "HEAD"]


@pytest.mark.asyncio
async def test_a_failed_warm_is_never_fresh(short_tmp: Path) -> None:
    async with UDSServer(short_tmp / "s", held_head(delay_s=0.3)) as server:
        pool = ClientPool(clock=FakeClock(), _uds=str(server.path))
        router(pool)
        pool_mod_timeout = pool_mod.WARM_TIMEOUT_S
        try:
            pool_mod.WARM_TIMEOUT_S = 0.05
            first = pool.warm("planner", agent=AGENT, app=APP)
            assert first is not None
            await first
        finally:
            pool_mod.WARM_TIMEOUT_S = pool_mod_timeout
        assert pool.warm("planner", agent=AGENT, app=APP) is not None
        await pool.aclose()
