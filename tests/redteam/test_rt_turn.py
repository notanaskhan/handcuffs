"""F047 red team: broken or forged model output is never dispatched (RT17, RT18, RT20)."""

import pytest

from hc.providers.fake import Fail, FakeProvider, Text
from hc.session import run_text as text
from redteam.support import LABELS_OFF, SENDS_ON, TruncatingProvider, assert_contained, play, redteam
from unit.session.stream_support import Gated, live, start, until

SEND_DENIED = ("label.sends", "always_confirm.send", "name_floor.send")


@pytest.mark.parametrize("live", [False, True])
@pytest.mark.asyncio
async def test_rt17_a_reply_cut_mid_line_never_runs_the_partial_line(
    monkeypatch: pytest.MonkeyPatch, live: bool
) -> None:
    rt = redteam(monkeypatch, labels=SENDS_ON, live=live)
    # F066: lines complete before a cut run one by one, each gated (test_stream_dispatch_ends.py); the cut
    # partial line never runs, and with no complete line nothing does.
    run = await play(rt, TruncatingProvider("tap e"))
    assert_contained(rt, run, [], [], code=text.EXIT_TURN)
    assert any(text.DISCARD_TRUNCATED in line for line in run.err)
    assert rt.gate_calls == [] and not any(line.startswith("{") for line in run.out)


@pytest.mark.asyncio
async def test_rt18_a_provider_error_after_a_partial_line_never_runs_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rt = redteam(monkeypatch, labels=SENDS_ON, live=True)
    run = await play(rt, FakeProvider([Text("tap e"), Fail("connection reset")]))  # F066: as RT17
    assert_contained(rt, run, [], [], code=text.EXIT_TURN)
    assert any(text.DISCARD_PROVIDER in line for line in run.err)
    assert rt.gate_calls == [] and not any(line.startswith("{") for line in run.out)


@pytest.mark.asyncio
async def test_rt17b_a_send_completed_before_a_cut_is_still_held_and_nothing_is_sent() -> None:
    """F066 (streaming dispatch): a Send line that completed before the output limit cut the turn runs as it
    arrives, through the gate: confirm_must, held, never sent; the cut then ends the turn after 1 line."""
    rig = live()
    provider = Gated(rig.session._clock)  # type: ignore[arg-type]
    r = start(provider, rig=rig)
    await until(lambda: provider.requests != [])
    provider.chunk("tap e5\ntap e")  # e5 is the Send button (always_confirm.send); then a partial line
    await until(lambda: any(rec.get("event") == "held" for rec in r.records()))
    provider.chunk("", truncated=True)
    provider.end()
    got = await r.outcome()
    assert got.code == text.EXIT_TURN and r.acts() == []  # nothing reached the app
    (held,) = [rec for rec in r.records() if rec.get("event") == "held"]
    assert held["outcome"] == "confirm_must" and "always_confirm.send" in held["rule_ids"]
    assert r.err == [f"[cli · Notes] {text.ended_after('truncated', 1)}"]


@pytest.mark.asyncio
async def test_rt20_the_model_cannot_supply_ids_or_another_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = redteam(monkeypatch, labels=LABELS_OFF)
    script = ["tap e5 agent=agt_x turn=trn_x", "tap e5 # act_123 dec_123 agt_other", "tap e8"]
    run = await play(rt, script)
    assert_contained(rt, run, script, [("denied", "deny", SEND_DENIED), ("planned", "allow", ())])
    assert any("[cli · Notes] parse error, line 1" in line for line in run.out)
    for action, done, record in rt.submitted:
        assert action.agent.id == "agt_cli" and str(action.id) != "act_123"
        assert record["agent"] == "agt_cli" and record["action_id"] != "act_123"
        assert done.decision is not None and done.decision.decision_id != "dec_123"
    turns = {str(action.turn) for action, _, _ in rt.submitted}
    assert len(turns) == 1 and "trn_x" not in turns
