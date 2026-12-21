"""F066 turn ends while the planner streams (docs/sprints/F066.md § 1.4, § 1.7, § 4.2; Rev 2 R1, R4, R6;
security LOW L1): which lines ran, the fixed end line, and that every way out closes the stream."""

import asyncio
from typing import Any

import pytest

from hc.session import run_text as text
from unit.session.stream_support import Gated, Running, answer, live, settle, start, until

pytestmark = pytest.mark.asyncio
TAG = "[cli · Notes]"
CANARY = "CANARY-66f0-do-not-print"


def acted(r: Running) -> list[str]:
    return [a.body.target.ref for a in r.acts()]


def cost_spans(r: Running) -> list[dict[str, Any]]:
    return [s for s in r.spans.rows if s["span"] == "cost"]


def closed_turn(r: Running) -> bool:
    (request,) = r.provider.requests[-1:]
    return r.session.ledger.accept(request.turn, 999, "x") is False


async def begin(*, held: bool = True) -> tuple[Running, Gated]:
    rig = live(held=held)
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    return r, provider


async def test_provider_error_after_line_2_runs_lines_1_and_2_only() -> None:  # R6 sibling
    r, provider = await begin()
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    answer(r, 0)
    provider.chunk("tap e9\ntap e12\n")
    await until(lambda: len(r.acts()) == 2)
    provider.fail(f"upstream said {CANARY}")  # recorded while act 2 waits: line 3 is queued but dropped
    await until(lambda: provider.closed)
    await settle(20)
    answer(r, 1)
    got = await r.outcome()
    assert got.code == text.EXIT_TURN and acted(r) == ["e8", "e9"]
    assert f"{TAG} {text.ended_after('provider', 2)}" in r.err
    assert text.DISCARD_PROVIDER not in "\n".join(r.err)
    assert CANARY not in "\n".join(r.out + r.err) and len(cost_spans(r)) == 1


async def test_truncated_after_two_lines_runs_two() -> None:  # R1a: the normal truncated outcome
    r, provider = await begin(held=False)
    provider.chunk("tap e8\ntap e9\n")
    await until(lambda: len(r.events("result")) == 2)
    provider.chunk("", truncated=True)  # Anthropic: emitted at message_stop
    provider.end()
    got = await r.outcome()
    assert got.code == text.EXIT_TURN and acted(r) == ["e8", "e9"]
    assert r.err == [f"{TAG} {text.ended_after('truncated', 2)}"]
    assert "cut off" in r.err[0] and "after 2 line(s) ran" in r.err[0]


async def test_provider_error_at_the_very_end_after_every_line_ran() -> None:  # R1b
    r, provider = await begin(held=False)
    provider.chunk("tap e8\ntap e9\n")
    await until(lambda: len(r.events("result")) == 2)
    provider.fail()
    got = await r.outcome()
    assert got.code == text.EXIT_TURN and acted(r) == ["e8", "e9"]
    assert r.err == [f"{TAG} {text.ended_after('provider', 2)}"]


async def test_a_refusal_after_lines_ran_has_its_own_line_and_record() -> None:  # security L1
    from hc.providers import anthropic_events

    r, provider = await begin(held=False)
    provider.chunk("tap e8\n")
    await until(lambda: len(r.events("result")) == 1)
    provider.fail(anthropic_events.STOPPED)
    got = await r.outcome()
    assert got.code == text.EXIT_TURN and acted(r) == ["e8"]
    assert r.err == [f"{TAG} {text.ended_after('refused', 1)}"]
    assert r.err[0].endswith("the provider stopped (refused) after 1 line(s) ran; nothing after that ran.")
    (end,) = r.events("turn_end")
    assert end == {"event": "turn_end", "agent": "agt_cli", "turn": provider.requests[0].turn,
                   "end": "refused", "ran": 1}  # fmt: skip


@pytest.mark.parametrize(
    "message", ["provider stopped the response (SAFETY)", "provider stopped the response"]
)
async def test_a_gemini_or_anthropic_stop_before_any_line_is_refused(message: str) -> None:
    r, provider = await begin()
    provider.fail(message)
    got = await r.outcome()
    assert got.code == text.EXIT_TURN and r.acts() == []
    assert r.err == [f"{TAG} {text.ended_after('refused', 0)}"]
    assert [e["end"] for e in r.events("turn_end")] == ["refused"]


async def test_a_lookalike_message_is_not_a_refusal() -> None:
    r, provider = await begin()
    provider.fail("provider stopped the responses, sort of")
    assert (await r.outcome()).code == text.EXIT_TURN
    assert r.err == [f"{TAG} {text.DISCARD_PROVIDER}"]


async def test_conflicting_resend_after_line_1_runs_line_1_only() -> None:  # R6 sibling
    r, provider = await begin()
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    provider.chunk("tap e9\n", seq=0)  # chunk 0 again with other text: the stream can't be trusted
    await until(lambda: provider.closed)
    await settle(20)
    answer(r, 0)
    got = await r.outcome()
    assert got.code == text.EXIT_TURN and acted(r) == ["e8"]
    assert r.err == [f"{TAG} {text.ended_after('stream', 1)}"]


@pytest.mark.parametrize("kind", ["provider", "truncated", "stream"])
async def test_a_failure_before_any_line_keeps_todays_line(kind: str) -> None:  # R6, zero lines
    r, provider = await begin()
    provider.chunk("tap e")
    if kind == "provider":
        provider.fail()
    elif kind == "truncated":
        provider.chunk("", truncated=True)
        provider.end()
    else:
        provider.chunk("tap e9\n", seq=0)
    got = await r.outcome()
    old = {
        "provider": text.DISCARD_PROVIDER,
        "truncated": text.DISCARD_TRUNCATED,
        "stream": text.DISCARD_STREAM,
    }
    assert got.code == text.EXIT_TURN and r.err == [f"{TAG} {old[kind]}"]
    assert r.acts() == [] and r.events("turn_end") == []


async def test_a_stale_step_wins_over_a_stream_failure_in_flight() -> None:  # mutant 19
    r, provider = await begin()
    provider.chunk("tap e8\ntap e9\n")
    await until(lambda: len(r.acts()) == 1)
    provider.fail()
    await until(lambda: provider.closed)
    await settle(20)
    answer(r, 0, "refused", "stale")  # the re-plan: a second planner request follows
    await until(lambda: len(provider.requests) == 2)
    assert closed_turn_of(r, 0)
    provider.chunk('say "again"\n')
    provider.end()
    got = await r.outcome()
    assert got.code == 0
    assert not any("failed mid-answer" in line or "turn discarded" in line for line in r.err)


def closed_turn_of(r: Running, index: int) -> bool:
    return r.session.ledger.accept(r.provider.requests[index].turn, 999, "x") is False


async def test_a_failed_act_ends_the_turn_with_only_its_result_line() -> None:
    r, provider = await begin()
    provider.chunk("tap e8\ntap e9\n")
    await until(lambda: len(r.acts()) == 1)
    provider.fail()
    await until(lambda: provider.closed)
    answer(r, 0, "failed", "no_effect")
    await until(lambda: len(provider.requests) == 2)  # F067: the line's own outcome (failed) re-plans
    provider.end()
    got = await r.outcome()
    assert got.code == text.EXIT_OK and acted(r) == ["e8"]
    assert not any("failed mid-answer" in line for line in r.err)


async def test_a_replan_closes_the_old_stream() -> None:
    r, provider = await begin()
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    answer(r, 0, "refused", "stale")
    await until(lambda: len(provider.requests) == 2)
    assert closed_turn_of(r, 0) and provider.requests[0].turn != provider.requests[1].turn
    provider.chunk('say "x"\n')
    provider.end()
    got = await r.outcome()
    assert got.code == 0, (r.err, r.out[-8:])


EXITS = ["ok", "provider", "truncated", "stream", "refused", "stop", "cancel", "stale", "act_failed"]


@pytest.mark.parametrize("how", EXITS)
async def test_every_exit_closes_the_feed(how: str) -> None:  # I8, mutants 4, 10, 17
    r, provider = await begin()
    provider.chunk("tap e8\n")
    await until(lambda: len(r.acts()) == 1)
    if how == "ok":
        answer(r, 0)
        provider.end()
    elif how in ("provider", "refused"):
        answer(r, 0)
        provider.fail("provider stopped the response" if how == "refused" else "x")
    elif how == "truncated":
        answer(r, 0)
        provider.chunk("", truncated=True)
    elif how == "stream":
        answer(r, 0)
        provider.chunk("tap e9\n", seq=0)
    elif how == "stop":
        r.session.stop_switch.stop("gesture")
    elif how == "stale":
        answer(r, 0, "refused", "stale")
        await until(lambda: len(provider.requests) == 2)
        provider.end()
    elif how == "act_failed":
        answer(r, 0, "failed", "no_effect")
        await until(lambda: len(provider.requests) == 2)  # F067: a failed step re-plans
        provider.end()
    if how == "cancel":  # F185's scope cancel: the turn task itself is cancelled mid-stream
        r.task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await r.task
    else:
        await r.outcome()
    assert provider.closed
    assert closed_turn_of(r, 0)
    assert len(cost_spans(r)) == len(provider.requests)  # one record per planner call, never two
    reader_tasks = [t for t in asyncio.all_tasks() if "TurnFeed" in repr(t.get_coro())]
    assert reader_tasks == []


async def test_a_parse_error_is_not_counted_as_a_line_that_ran() -> None:  # mutant 11 (n counts parse errors)
    r, provider = await begin(held=False)
    provider.chunk("tap e8\nblorp\n")
    await until(lambda: len(r.events("result")) == 1 and any("parse error" in line for line in r.out))
    provider.fail()
    got = await r.outcome()
    assert got.code == text.EXIT_TURN and acted(r) == ["e8"]
    assert r.err == [f"{TAG} {text.ended_after('provider', 1)}"]
