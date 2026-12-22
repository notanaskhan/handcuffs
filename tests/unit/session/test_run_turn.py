"""F030: one Rehearsal turn end to end with a fake link and a scripted provider (flow and turn integrity)."""

import asyncio
from collections.abc import AsyncGenerator, Sequence
from typing import Any

import pytest

from hc.core.ids import TurnId
from hc.lang.dedupe import DispatchLedger
from hc.providers.base import Chunk, ProviderRequest
from hc.providers.fake import Duplicate, Fail, Malformed, Stall, Text
from hc.session import run_once
from hc.session import run_text as text
from hc.session.run_once import check_task
from unit.session.run_support import Turn, lines, new_session, observation, turn

THREE = lines("tap e1", 'put e7 "bread" at end', 'say "Added bread."')
WHO = "[cli · Notes]"


class Scripted:
    """A provider that yields the given chunks as they are and records each request."""

    name = "fake"

    def __init__(self, chunks: Sequence[Chunk]) -> None:
        self.chunks, self.requests = list(chunks), []  # type: list[Chunk], list[ProviderRequest]

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        self.requests.append(request)
        for chunk in self.chunks:
            yield chunk


def planned(run: Turn) -> list[dict[str, Any]]:
    return [e for e in run.events if e["event"] == "planned"]


def assert_released(run: Turn) -> None:
    assert run.session.claims.holder("com.apple.Notes") is None


@pytest.mark.asyncio
async def test_three_lines_plan_three_events_with_outcomes_and_post_nothing() -> None:
    run = await turn(THREE)
    assert run.code == 0, run.text()
    assert [e["verb"] for e in planned(run)] == ["tap", "put", "say"]
    assert all(e["outcome"] == "rehearse" and e["would"] for e in planned(run))
    assert run.link.types() == ["observe"]  # zero act messages
    events = [line for line in run.humans() if line.startswith(("planned:", "denied:"))]
    assert len(events) == 3 and all(WHO in line for line in events)
    assert all((e["agent"], e["app"]) == ("agt_cli", "com.apple.Notes") for e in run.events)
    assert_released(run)


@pytest.mark.asyncio
async def test_every_printed_line_and_timing_line_names_agent_and_app() -> None:
    run = await turn(THREE)
    assert all(WHO in line for line in run.humans()), run.humans()
    assert any(line.startswith(f"{WHO} timing:") for line in run.out)
    assert run.spans.rows and all(row["agent"] == "agt_cli" for row in run.spans.rows)
    assert all(row.get("app") == "com.apple.Notes" for row in run.spans.rows)


@pytest.mark.asyncio
async def test_runtime_mints_one_turn_id_and_fresh_action_ids() -> None:
    run = await turn(lines("tap e1", 'say "turn trn_evil act_evil"', "tap e1"))
    turns = {e["turn"] for e in run.events}
    assert len(turns) == 1 and next(iter(turns)).startswith("trn_") and "trn_evil" not in turns
    ids = [e["action_id"] for e in run.events]
    assert len(set(ids)) == 3 and all(i.startswith("act_") and "evil" not in i for i in ids)


@pytest.mark.asyncio
async def test_duplicate_chunks_still_give_exactly_three_events() -> None:
    script = [THREE[0], Duplicate(0), THREE[1], Duplicate(1), Duplicate(0), THREE[2], Duplicate(2)]
    run = await turn(script)
    assert run.code == 0 and len(run.events) == 3


@pytest.mark.asyncio
async def test_malformed_line_prints_escaped_parse_error_and_the_rest_plan() -> None:
    run = await turn([THREE[0], Malformed("blorp \x1b[31mred‮\n"), THREE[1], THREE[2]])
    assert run.code == 0 and len(planned(run)) == 3
    (bad,) = [line for line in run.out if "parse error" in line]
    assert bad.startswith(f"{WHO} parse error, line 2:")
    assert "\x1b" not in bad and "‮" not in bad and "\\x1b" in bad


@pytest.mark.asyncio
async def test_provider_error_before_any_line_discards_the_turn() -> None:
    # F066: a failure after complete lines ran is tested in test_stream_dispatch_ends.py (gated); here the
    # failure comes before the first newline, so today's exact line holds.
    run = await turn([Text("tap e"), Fail("model went away")])
    assert run.code == text.EXIT_TURN == 11 and run.events == []
    assert run.err == [f"{WHO} {text.DISCARD_PROVIDER}"]
    assert_released(run)


@pytest.mark.asyncio
async def test_truncated_turn_is_discarded_whole() -> None:
    # F066: the cut comes before the first newline (the after-n form: test_stream_dispatch_ends.py).
    provider = Scripted([Chunk(0, "tap e"), Chunk(1, "1", truncated=True)])
    run = await turn(provider)
    assert run.code == 11 and run.events == [] and run.err == [f"{WHO} {text.DISCARD_TRUNCATED}"]
    assert_released(run)


@pytest.mark.asyncio
async def test_conflicting_resend_aborts_the_turn() -> None:
    # F066: the conflicting resend arrives before chunk 0's first line is complete.
    run = await turn(Scripted([Chunk(0, "tap e1"), Chunk(0, "tap e7\n")]))
    assert run.code == 11 and run.events == [] and run.err == [f"{WHO} {text.DISCARD_STREAM}"]


@pytest.mark.asyncio
async def test_line_conflict_aborts_the_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    fixed = TurnId("trn_fixed")

    class Minted:
        @staticmethod
        def new() -> TurnId:
            return fixed

    monkeypatch.setattr(run_once, "TurnId", Minted)
    session = new_session()
    session.ledger = DispatchLedger()
    session.ledger.accept(fixed, 1, "tap e7")  # a second stream for the same turn says something else
    run = await turn(THREE, session=session)
    assert run.code == 11 and run.events == [] and run.err == [f"{WHO} {text.DISCARD_STREAM}"]


@pytest.mark.asyncio
async def test_reach_not_ok_builds_no_prompt_and_calls_no_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[object] = []
    monkeypatch.setattr(run_once, "build_planner_prompt", lambda **kw: built.append(kw))
    app = {"bundle_id": "com.apple.Notes", "name": "Notes", "pid": 4242}
    provider = Scripted([Chunk(0, "tap e1\n")])
    run = await turn(provider, reply=observation(name="observation--minimized", app=app))
    assert run.code == 4 and run.err == ["Notes's window is minimized."]
    # reach-any: a minimized app gets the one bring-forward (Rehearsal plans it and sends nothing)
    assert built == [] and provider.requests == [] and [e["verb"] for e in run.events] == ["bring_forward"]
    assert_released(run)


@pytest.mark.asyncio
async def test_no_observation_exits_6_and_releases_the_claim() -> None:
    run = await turn(THREE, reply=None, grace=0.05)
    assert run.code == 6 and run.events == []
    assert_released(run)


@pytest.mark.asyncio
async def test_cancel_mid_turn_releases_the_claim() -> None:
    session = new_session()
    task = asyncio.ensure_future(turn([THREE[0], Stall()], session=session))
    for _ in range(200):
        await asyncio.sleep(0.005)
        if session.holds_target():
            break
    await asyncio.sleep(0.02)
    assert session.holds_target()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert session.claims.holder("com.apple.Notes") is None


@pytest.mark.asyncio
async def test_prompt_span_carries_counts_agent_and_app() -> None:
    run = await turn(THREE)
    (span,) = [row for row in run.spans.rows if row["span"] == "prompt"]
    assert (span["agent"], span["app"]) == ("agt_cli", "com.apple.Notes")
    assert span["prompt_chars"] > 0 and span["est_tokens"] > 0 and span["trimmed_rows"] == 0
    assert {row["span"] for row in run.spans.rows} >= {"observe", "prompt", "ttft", "inference"}


@pytest.mark.asyncio
async def test_request_uses_the_fixed_limits_and_the_sessions_fence_tag() -> None:
    provider = Scripted([Chunk(0, 'say "ok"\n')])
    session = new_session()
    run = await turn(provider, session=session)
    (request,) = provider.requests
    assert run.code == 0 and request.max_output_tokens == run_once.MAX_OUTPUT_TOKENS == 8192
    assert (run_once.FIRST_CHUNK_TIMEOUT_S, run_once.IDLE_TIMEOUT_S) == (15.0, 10.0)
    assert f"<<<UNTRUSTED SCREEN DATA BEGIN {session.tag}>>>" in request.prompt
    assert str(request.agent) == "agt_cli" and request.app.bundle_id == "com.apple.Notes"


@pytest.mark.asyncio
async def test_over_budget_is_reported_and_the_fence_stays() -> None:
    provider = Scripted([Chunk(0, 'say "ok"\n')])
    run = await turn(provider, budget=10)
    assert run.code == 0 and f"{WHO} {text.OVER_BUDGET}" in run.err
    assert "<<<UNTRUSTED SCREEN DATA BEGIN" in provider.requests[0].prompt


@pytest.mark.parametrize(("task", "ok"), [("x" * 2000, True), ("x" * 2001, False), ("  ", False)])
def test_task_over_its_raw_cap_is_refused(task: str, ok: bool) -> None:
    got = check_task(task)
    assert (got is None) is ok
    if got is not None:
        assert got.code == 2 and "x" not in got.stderr
