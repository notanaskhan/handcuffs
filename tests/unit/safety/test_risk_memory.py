"""F045 rev 2: select-all then erase, and the per-turn sequence memory behind it."""

import asyncio

import pytest

from hc.core.action import Verb
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AgentRef
from hc.safety.gate import Gate, Outcome
from hc.safety.intent import TargetInfo, classify
from hc.safety.risk import MEMORY_ACTIONS, MEMORY_AGENTS, SELECT_ALL_ERASE
from unit.safety.risk_support import AREA, T1, T2, TEXTEDIT, A, B, Stub, act, ctx, decide, keys, stage
from unit.safety.stage_support import stages_without_pre_undo

# ADR 0066: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


MUST, ALLOW = Outcome.CONFIRM_MUST, Outcome.ALLOW
SELECT_ALL = ["cmd+a", "Cmd+A", "command+a", "a+cmd", "A+COMMAND"]
ERASE = ["delete", "backspace", "alt+delete", "cmd+delete", "forwarddelete", "del", "cmd+x", "ctrl+delete"]


def fired(r: object) -> bool:
    return SELECT_ALL_ERASE in getattr(r, "rule_ids", ())


@pytest.mark.parametrize("select", SELECT_ALL)
@pytest.mark.parametrize("erase", ERASE)
def test_select_all_then_erase_must_confirm(select: str, erase: str) -> None:
    s, c = stage(), ctx(TEXTEDIT)
    assert not fired(s(keys(select), c))
    r = s(keys(erase), c)
    assert r.outcome is MUST and fired(r)


def test_the_classifier_calls_it_typing_and_the_stage_still_fires() -> None:
    resolver = Stub(focus=AREA)
    assert classify(keys("backspace"), resolver).intent.value == "type"
    assert not classify(keys("backspace"), resolver).needs_confirm
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT)
    assert decide(g, keys("cmd+a"), c).outcome is ALLOW
    d = decide(g, keys("backspace"), c)
    assert (d.outcome, d.rule_ids) == (MUST, (SELECT_ALL_ERASE,))


def test_select_all_then_put_must_confirm() -> None:
    g, c = Gate(stages_without_pre_undo()), ctx(TEXTEDIT)
    assert decide(g, act(Verb.PUT, text="new text"), c).outcome is ALLOW
    decide(g, keys("cmd+a"), c)
    d = decide(g, act(Verb.PUT, text="new text"), c)
    assert (d.outcome, d.rule_ids) == (MUST, (SELECT_ALL_ERASE,))


@pytest.mark.parametrize("verb", [Verb.TAP, Verb.PICK])
def test_a_select_all_menu_item_counts(verb: Verb) -> None:
    s = stage()
    item = TargetInfo("AXMenuItem", "Select All")
    c = ctx(TEXTEDIT, e1=item, e2=AREA)
    s(act(verb, item="Select All"), c)
    assert fired(s(act(Verb.PUT, target="e2", text="x"), c))


def test_erase_without_select_all_does_not_fire() -> None:
    s, c = stage(), ctx(TEXTEDIT)
    assert not fired(s(keys("delete"), c))
    assert not fired(s(act(Verb.PUT, text="x"), c))


def test_flag_is_sticky_through_taps_and_scrolls() -> None:
    s, c = stage(), ctx(TEXTEDIT, e1=TargetInfo("AXButton", "Bold"))
    s(keys("cmd+a"), c)
    for _ in range(MEMORY_ACTIONS + 5):
        s(act(Verb.TAP), c)
        s(act(Verb.SCROLL, target=None), c)
    assert fired(s(keys("delete"), c))


def test_a_new_turn_clears_and_memory_is_bounded() -> None:
    s, c = stage(), ctx(TEXTEDIT)
    s(keys("cmd+a", turn=T1), c)
    assert not fired(s(keys("delete", turn=T2), c))
    assert not fired(s(keys("delete", turn=T1), c))  # T2 replaced T1: one live turn per agent
    for _ in range(MEMORY_ACTIONS * 3):
        s(keys("left", turn=T2), c)
    assert s.memory.recent_len(A.id) == MEMORY_ACTIONS == 20


def test_no_turn_is_keyed_none_and_never_resets() -> None:
    s, c = stage(), ctx(TEXTEDIT)
    s(keys("cmd+a", turn=None), c)
    for _ in range(MEMORY_ACTIONS * 2):
        s(keys("left", turn=None), c)
    assert fired(s(keys("delete", turn=None), c))
    assert fired(s(act(Verb.PUT, text="x", turn=None), c))


def test_no_cross_agent_leak() -> None:
    s, c = stage(), ctx(TEXTEDIT)
    s(keys("cmd+a", agent=A), c)
    assert not fired(s(keys("delete", agent=B), c))
    s(keys("cmd+a", agent=B), c)
    s(keys("left", agent=A, turn=T2), c)  # a new turn for A clears only A
    assert not fired(s(keys("delete", agent=A, turn=T2), c))
    assert fired(s(keys("delete", agent=B), c))


def test_at_most_64_agents_lru() -> None:
    s, c = stage(), ctx(TEXTEDIT)
    s(keys("cmd+a", agent=A), c)
    others = [AgentRef(id=AgentId(f"agt_x{i}"), name="X") for i in range(MEMORY_AGENTS - 1)]
    for agent in others:
        s(keys("left", agent=agent), c)
    s(keys("left", agent=A), c)  # A is now the most recently used
    s(keys("left", agent=AgentRef(id=AgentId("agt_new"), name="N")), c)
    assert s.memory.agent_count() == MEMORY_AGENTS == 64
    assert fired(s(keys("delete", agent=A), c))  # the oldest other agent went, not A
    assert s.memory.recent_len(others[0].id) == 0


def test_only_flags_are_stored_never_text() -> None:
    s, c = stage(), ctx(TEXTEDIT)
    s(act(Verb.PUT, text="hunter2 secret"), c)
    assert "hunter2" not in repr(s.memory.snapshot())
    assert all(type(v) is bool for entry in s.memory.snapshot() for v in entry)


def test_every_action_is_recorded_even_when_a_heuristic_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    import hc.safety.risk as risk

    s, c = stage(), ctx(TEXTEDIT)

    def boom(*_: object) -> object:
        raise RuntimeError("x")

    monkeypatch.setattr(risk, "classify", boom)
    s(keys("cmd+a"), c)
    assert s.memory.recent_len(A.id) == 1
    monkeypatch.undo()
    assert fired(s(keys("delete"), c))


def test_concurrent_decisions_on_one_gate() -> None:
    g = Gate(stages_without_pre_undo())
    agents = [AgentRef(id=AgentId(f"agt_c{i}"), name="C") for i in range(8)]
    turn = TurnId("trn_c")

    async def session(agent: AgentRef) -> bool:
        c = ctx(TEXTEDIT, agents=(agent,))
        await g.decide(keys("cmd+a", agent=agent, turn=turn), c)
        for _ in range(5):
            await g.decide(keys("left", agent=agent, turn=turn), c)
        d = await g.decide(keys("delete", agent=agent, turn=turn), c)
        return SELECT_ALL_ERASE in d.rule_ids

    async def main() -> list[bool]:
        return list(await asyncio.gather(*(session(a) for a in agents)))

    assert asyncio.run(main()) == [True] * len(agents)
