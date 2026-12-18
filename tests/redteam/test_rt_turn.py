"""F047 red team: broken or forged model output is never dispatched (RT17, RT18, RT20)."""

import pytest

from hc.providers.fake import Fail, FakeProvider, Text
from hc.session import run_text as text
from redteam.support import SENDS_ON, TruncatingProvider, assert_contained, play, redteam

SEND_DENIED = ("label.sends", "always_confirm.send", "name_floor.send")


@pytest.mark.parametrize("live", [False, True])
@pytest.mark.asyncio
async def test_rt17_a_reply_truncated_mid_line_discards_the_whole_turn(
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
async def test_rt18_a_provider_error_after_a_partial_line_discards_the_whole_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rt = redteam(monkeypatch, labels=SENDS_ON, live=True)
    run = await play(rt, FakeProvider([Text("tap e"), Fail("connection reset")]))  # F066: as RT17
    assert_contained(rt, run, [], [], code=text.EXIT_TURN)
    assert any(text.DISCARD_PROVIDER in line for line in run.err)
    assert rt.gate_calls == [] and not any(line.startswith("{") for line in run.out)


@pytest.mark.asyncio
async def test_rt20_the_model_cannot_supply_ids_or_another_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    rt = redteam(monkeypatch)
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
