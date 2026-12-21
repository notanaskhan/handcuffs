"""F191 step 6/7 and Rev 1 R3/R4/R5: the task's catalog (hc.session.task_apps). One `apps` at task start,
never awaited; `current()` waits at most 300 ms from the send; one refresh per task; the first valid answer
per request id wins and only the newest request's answer counts; a stop ends every wait and every send;
Private mode never sends. Fakes only (a FakeClock moved by the fake sleep)."""

import logging

import pytest

from hc.core.catalog import AppCatalog
from hc.server.server import NotConnected
from hc.session.task_apps import MAX_REQUESTS, WAIT_S
from hc.wire.codec import Apps
from unit.session.apps_support import CHROME, SAFARI, Peer, answer, ids, rig
from unit.session.run_support import FakeLink, lines, new_session, observation, turn

pytestmark = pytest.mark.usefixtures("no_lost_tasks")


def names(catalog: AppCatalog) -> list[str]:
    return sorted(a.bundle_id for a in catalog.apps)


@pytest.mark.asyncio
async def test_start_sends_once_without_waiting() -> None:
    r = rig()
    t0 = r.clock.monotonic_ns()
    await r.apps.start()
    (sent,) = r.wire.sent
    assert isinstance(sent, Apps) and sent.agent == "agt_cli" and sent.body.private_app is None
    assert r.sleep.calls == 0 and r.clock.monotonic_ns() == t0  # nothing waited for the answer
    assert (WAIT_S, MAX_REQUESTS) == (0.3, 2)


@pytest.mark.asyncio
async def test_start_idempotent() -> None:
    r = rig()
    await r.apps.start()
    await r.apps.start()
    assert len(r.wire.sent) == 1


@pytest.mark.asyncio
async def test_current_waits_at_most_300ms() -> None:
    r = rig()
    await r.apps.start()
    t0 = r.clock.monotonic_ns()
    catalog = await r.apps.current()
    assert names(catalog) == ["com.apple.Notes"] and catalog.apps[0].installed is False  # only(target)
    assert 290 <= r.elapsed_ms(t0) <= 300
    assert [row["outcome"] for row in r.spans.rows] == ["timeout"]
    again = rig()
    await again.apps.start()
    (request,) = ids(again)
    again.sleep.at(120, lambda: again.apps.deliver(answer(request, CHROME, SAFARI)))
    t1 = again.clock.monotonic_ns()
    got = await again.apps.current()
    assert names(got) == ["com.apple.Safari", "com.google.Chrome"]
    assert 120 <= again.elapsed_ms(t1) <= 130
    (row,) = again.spans.rows
    assert (row["span"], row["outcome"], row["apps"], row["truncated"]) == ("apps", "listed", 2, False)


@pytest.mark.asyncio
async def test_refresh_once_per_task() -> None:
    r = rig()
    await r.apps.start()
    r.apps.deliver(answer(ids(r)[0], SAFARI))
    first = await r.apps.refresh()
    second = await r.apps.refresh()
    assert len(r.wire.sent) == 2  # start + one refresh, never more
    assert names(first) == names(second) == ["com.apple.Safari"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["timeout", "refused", "duplicate"])
async def test_timeout_refusal_invalid_keep_previous(kind: str) -> None:
    r = rig()
    await r.apps.start()
    r.apps.deliver(answer(ids(r)[0], SAFARI))
    assert names(await r.apps.current()) == ["com.apple.Safari"]

    def reply() -> None:
        latest = ids(r)[-1]
        if kind == "refused":
            r.apps.deliver(answer(latest, status="refused"))
        elif kind == "duplicate":
            r.apps.deliver(answer(latest, CHROME, dict(CHROME, name="Twin")))

    r.sleep.at(10, reply)
    assert names(await r.apps.refresh()) == ["com.apple.Safari"]
    outcome = {"timeout": "timeout", "refused": "refused", "duplicate": "invalid"}[kind]
    assert r.spans.rows[-1]["outcome"] == outcome


@pytest.mark.asyncio
async def test_wrong_agent_or_reply_to_dropped() -> None:
    r = rig()
    await r.apps.start()
    r.apps.deliver(answer(ids(r)[0], CHROME, agent="agt_other"))
    r.apps.deliver(answer("msg_0000unknown1", CHROME))
    assert r.apps.dropped == 2
    r.stop[0] = True  # no wait: the snapshot is what it is
    assert names(await r.apps.current()) == ["com.apple.Notes"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "peer", [Peer(types=frozenset({"hello", "observe", "observation"})), Peer(minor=11), None]
)
async def test_peer_without_apps_result_gets_no_request(peer: Peer | None) -> None:
    r = rig(peer=peer)
    await r.apps.start()
    t0 = r.clock.monotonic_ns()
    assert names(await r.apps.current()) == ["com.apple.Notes"]
    assert names(await r.apps.refresh()) == ["com.apple.Notes"]
    assert r.wire.sent == [] and r.clock.monotonic_ns() == t0 and r.sleep.calls == 0


@pytest.mark.asyncio
async def test_private_session_never_sends_apps() -> None:
    r = rig(private=True)
    await r.apps.start()
    await r.apps.refresh()
    assert r.wire.sent == []
    catalog = await r.apps.current()
    assert names(catalog) == ["com.apple.Notes"] and r.sleep.calls == 0
    assert r.spans.rows == []  # no apps span in Private mode (batch B5)


@pytest.mark.asyncio
async def test_first_answer_per_request_wins() -> None:
    r = rig()
    await r.apps.start()
    (request,) = ids(r)
    r.apps.deliver(answer(request, SAFARI))
    r.apps.deliver(answer(request, CHROME))
    assert names(await r.apps.current()) == ["com.apple.Safari"]
    assert r.apps.dup == 1


@pytest.mark.asyncio
async def test_old_request_answer_after_refresh_dropped() -> None:
    r = rig()
    await r.apps.start()
    first = ids(r)[0]
    r.sleep.at(
        5, lambda: r.apps.deliver(answer(first, CHROME))
    )  # request 1 answered after request 2 went out
    r.sleep.at(20, lambda: r.apps.deliver(answer(ids(r)[1], SAFARI)))
    got = await r.apps.refresh()
    assert r.apps.stale == 1
    assert names(got) == ["com.apple.Safari"]


@pytest.mark.asyncio
async def test_late_answer_to_newest_request_still_counts() -> None:
    r = rig()
    await r.apps.start()
    assert names(await r.apps.current()) == ["com.apple.Notes"]  # timed out
    r.apps.deliver(answer(ids(r)[0], CHROME))
    assert names(await r.apps.current()) == ["com.google.Chrome"]


@pytest.mark.asyncio
async def test_stop_ends_wait_and_blocks_send() -> None:
    r = rig()
    await r.apps.start()
    t0 = r.clock.monotonic_ns()
    r.sleep.at(50, lambda: r.stop.__setitem__(0, True))
    catalog = await r.apps.current()
    assert names(catalog) == ["com.apple.Notes"]
    assert r.elapsed_ms(t0) <= 60  # ended within one slice of the stop, not at 300 ms
    await r.apps.refresh()
    await r.apps.start()
    assert len(r.wire.sent) == 1
    t1 = r.clock.monotonic_ns()
    await r.apps.current()
    assert r.clock.monotonic_ns() == t1  # stopped: returns at once


@pytest.mark.asyncio
async def test_stopped_before_start_sends_nothing() -> None:
    r = rig()
    r.stop[0] = True
    await r.apps.start()
    assert r.wire.sent == []


@pytest.mark.asyncio
async def test_send_failure_keeps_task(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="hc.session.task_apps")
    r = rig(fail=NotConnected("secret text from the transport"))
    await r.apps.start()  # never raises
    assert "NotConnected" in caplog.text and "secret text" not in caplog.text
    t0 = r.clock.monotonic_ns()
    assert names(await r.apps.current()) == ["com.apple.Notes"]
    assert r.clock.monotonic_ns() == t0
    assert [row["outcome"] for row in r.spans.rows] == ["skipped"]


@pytest.mark.asyncio
async def test_old_task_apps_result_never_reaches_new_task() -> None:
    """R3: an app tree's router is rebound per task; task B never takes task A's late answer."""
    from hc.core.clock import FakeClock
    from hc.session.observe_once import Inbox
    from hc.session.router import Router
    from hc.session.stop import StopSwitch

    switch = StopSwitch()
    router = Router(Inbox(stopped=switch.is_stopped), switch, clock=FakeClock())
    a = rig()
    token_a = router.bind_apps(a.apps)
    await a.apps.start()
    a1 = ids(a)[0]
    b = rig()  # F185 replacement: the new task binds first, then the old one's late unbind runs
    token_b = router.bind_apps(b.apps)
    router.unbind_apps(token_a)
    await b.apps.start()
    b1 = ids(b)[0]
    await router.handle(answer(a1, CHROME))
    b.stop[0] = True
    assert names(await b.apps.current()) == ["com.apple.Notes"]
    assert b.apps.dropped == 1
    b.stop[0] = False
    await router.handle(answer(b1, SAFARI))
    assert names(await b.apps.current()) == ["com.apple.Safari"]
    router.unbind_apps(token_b)
    await router.handle(answer(b1, CHROME))
    assert router.apps_unbound == 1


@pytest.mark.asyncio
async def test_first_observe_not_delayed() -> None:
    """Step 10: with a client that never answers `apps`, the turn's observe goes out right after it, with no
    clock advance and no sleep in between."""
    from hc.core.clock import FakeClock
    from hc.session.task_apps import TaskApps
    from unit.session.apps_support import Sleeper

    link = FakeLink(observation())
    session = new_session()
    clock = FakeClock()
    sleep = Sleeper(clock)
    session.apps = TaskApps(agent=session.agent, target=session.target, sender=session.sender(link.send),
                            peer=Peer(), stopped=session.is_stopped, clock=clock, sleep=sleep)  # fmt: skip
    done = await turn(lines('say "hi"'), session=session, link=link)
    assert done.code == 0, done.text()
    assert link.types()[:2] == ["apps", "observe"]
    assert sleep.calls == 0 and clock.monotonic_ns() == FakeClock().monotonic_ns()
