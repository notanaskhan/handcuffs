"""F040: permission labels through the full gate (docs/sprints/F040.md, rev 2)."""

import asyncio
import dataclasses

import pytest

from hc.core.action import Verb
from hc.safety.gate import REASON, RULE_ID, Gate, GateContext, Mode, Outcome
from hc.safety.hard_deny import APP_TOUCHING, EXEMPT
from hc.safety.intent import TargetInfo
from hc.safety.label_stage import LabelStage
from hc.safety.labels import LABEL_RULES, Labels, may_observe
from hc.safety.stages import default_stages
from unit.safety.gate_support import AGENT, Stub, action
from unit.safety.label_support import (
    ALL_ON,
    BUTTON,
    FIELD,
    NAMES,
    OTHER,
    POPUP,
    gate,
    gctx,
    keys,
    off,
    pick,
    put,
    stage,
)
from unit.safety.stage_support import stages_without_pre_undo

DENY = Outcome.DENY


def denied(d: object, rule: str) -> bool:
    return getattr(d, "outcome", None) is DENY and getattr(d, "rule_ids", ())[:1] == (rule,)


def verb_action(verb: Verb) -> object:
    args: dict[str, str | int] = {"put": {"text": "hi"}, "keys": {"combo": "down"}, "pick": {"item": "Open"},
                                  "launch": {"app": "Mail"}}.get(verb.value, {})  # fmt: skip
    target = "e1" if verb in (Verb.TAP, Verb.PUT, Verb.PICK) else None
    return action(verb, target=target, args=args)


# --- the type --------------------------------------------------------------------------------------------


def test_default_is_all_off_and_frozen() -> None:
    labels = Labels()
    assert (labels.reads, labels.types, labels.sends, labels.spends, labels.agent) == (False,) * 4 + (None,)
    with pytest.raises(dataclasses.FrozenInstanceError):
        labels.reads = True  # type: ignore[misc]


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("bad", [1, 0, "yes", None, 1.0, [True]])
def test_flags_are_exact_bools(name: str, bad: object) -> None:
    with pytest.raises(TypeError):
        Labels(agent=AGENT, **{name: bad})  # type: ignore[arg-type]


def test_agent_must_be_an_agent_ref() -> None:
    with pytest.raises(TypeError):
        Labels(agent="agt_1", reads=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Labels(True, True, True, True)  # type: ignore[misc]  # keyword-only: no positional mix-ups


@pytest.mark.parametrize("bad", [{"reads": True}, True, "all", (True,) * 4])
def test_context_labels_type_checked(bad: object) -> None:
    with pytest.raises(TypeError):
        GateContext(resolver=Stub(), labels=bad)  # type: ignore[arg-type]
    assert GateContext(resolver=Stub()).labels is None


def test_rule_ids_pinned() -> None:
    assert (
        frozenset({"label.reads", "label.types", "label.sends", "label.spends", "label.unknown"})
        == LABEL_RULES
    )
    assert all(RULE_ID.fullmatch(r) for r in LABEL_RULES)
    assert LabelStage.name == "labels"


def test_stage_order_is_pinned_relatively() -> None:
    names = [s.name for s in default_stages()]
    for before, after in [("hard_deny", "labels"), ("labels", "scope"), ("scope", "always_confirm"),
                          ("always_confirm", "risk"), ("risk", "name_floor")]:  # fmt: skip
        assert names.index(before) < names.index(after)
    assert names.count("labels") == 1


# --- each label off --------------------------------------------------------------------------------------


def test_types_off_denies_put() -> None:
    d = gate(put("hello"), gctx(off("types"), e1=TargetInfo(FIELD, "Title")))
    assert denied(d, "label.types")


@pytest.mark.parametrize("combo", ["a", "shift+a", "space", "cmd+v", "delete", "alt+delete", "forwarddelete"])
def test_types_off_denies_typing_paste_and_erase_keys(combo: str) -> None:
    assert denied(gate(keys(combo), gctx(off("types"))), "label.types")


@pytest.mark.parametrize("combo", ["down", "tab", "cmd+c", "escape"])
def test_types_off_leaves_navigation_keys(combo: str) -> None:
    assert stage(keys(combo), gctx(off("types"))).outcome is Outcome.ALLOW


def test_sends_off_denies_send_not_confirms() -> None:
    d = gate(action(), gctx(off("sends"), e1=TargetInfo(BUTTON, "Send")))
    assert denied(d, "label.sends")
    assert denied(gate(keys("return"), gctx(off("sends"))), "label.sends")
    assert denied(gate(keys("cmd+shift+d"), gctx(off("sends"), focus=TargetInfo("AXGroup", "Mail"))),
                  "label.sends")  # fmt: skip


def test_spends_off_denies_pay() -> None:
    assert denied(gate(action(), gctx(off("spends"), e1=TargetInfo(BUTTON, "Pay"))), "label.spends")


@pytest.mark.parametrize("verb", [Verb.LOOK, Verb.FIND])
def test_reads_off_denies_look_and_find(verb: Verb) -> None:
    assert denied(gate(action(verb, target=None), gctx(off("reads"))), "label.reads")
    assert may_observe(off("reads"), AGENT) is False
    assert may_observe(ALL_ON, AGENT) is True


@pytest.mark.parametrize("verb", sorted(APP_TOUCHING))
def test_reads_off_denies_every_app_touching_verb(verb: Verb) -> None:
    c = gctx(off("reads"), e1=TargetInfo(BUTTON, "Open"))
    assert stage(verb_action(verb), c).rule_ids == ("label.reads",)  # type: ignore[arg-type]


# --- all on: every other rule still applies --------------------------------------------------------------


def test_all_on_gives_normal_outcomes() -> None:
    send = gate(action(), gctx(ALL_ON, e1=TargetInfo(BUTTON, "Send")))
    assert send.outcome is Outcome.CONFIRM_MUST
    assert not any(r.startswith("label.") for r in send.rule_ids)
    plain = gate(put("hello"), gctx(ALL_ON, e1=TargetInfo(FIELD, "Title")))
    assert plain.outcome is Outcome.ALLOW


@pytest.mark.parametrize("labels", [ALL_ON, off("types"), Labels(), None])
def test_hard_deny_still_wins(labels: Labels | None) -> None:
    secret = TargetInfo("AXSecureTextField", "Password", secure=True)
    d = gate(put("hunter2"), gctx(labels, e1=secret))
    assert d.outcome is DENY
    assert d.rule_ids[0] == "deny.secure_field"


@pytest.mark.parametrize("verb", list(Verb))
def test_all_on_stage_always_allows(verb: Verb) -> None:
    c = gctx(ALL_ON, e1=TargetInfo(BUTTON, "Send"))
    assert stage(verb_action(verb), c).outcome is Outcome.ALLOW  # type: ignore[arg-type]


# --- None, Labels(), the agent ---------------------------------------------------------------------------


@pytest.mark.parametrize("verb", list(Verb))
def test_none_denies_app_touching_and_passes_exempt(verb: Verb) -> None:
    r = stage(verb_action(verb), gctx(None, e1=TargetInfo(BUTTON, "Open")))  # type: ignore[arg-type]
    if verb in EXEMPT:
        assert r.outcome is Outcome.ALLOW
    else:
        assert r.outcome is DENY
        assert r.rule_ids and all(rid in LABEL_RULES for rid in r.rule_ids)


@pytest.mark.parametrize("verb", list(Verb))
@pytest.mark.parametrize("empty", [Labels(), Labels(reads=True, types=True, sends=True, spends=True)])
def test_all_off_or_agentless_behaves_like_none(verb: Verb, empty: Labels) -> None:
    a = verb_action(verb)
    t = TargetInfo(BUTTON, "Open")
    assert stage(a, gctx(empty, e1=t)) == stage(a, gctx(None, e1=t))  # type: ignore[arg-type]


@pytest.mark.parametrize("labels", [ALL_ON, off("types")])
def test_labels_of_another_agent_deny_unknown(labels: Labels) -> None:
    theirs = dataclasses.replace(labels, agent=OTHER)
    d = gate(action(), gctx(theirs, e1=TargetInfo(BUTTON, "Open")))
    assert denied(d, "label.unknown")
    assert may_observe(theirs, AGENT) is False


def test_exempt_verbs_pass_the_full_gate_with_no_labels() -> None:
    for verb in EXEMPT:
        assert gate(verb_action(verb), gctx(None)).outcome is not DENY  # type: ignore[arg-type]


# --- rehearsal, reasons ----------------------------------------------------------------------------------


def test_label_deny_stays_deny_in_rehearsal() -> None:
    c = gctx(off("sends"), mode=Mode.REHEARSAL, e1=TargetInfo(BUTTON, "Send"))
    d = asyncio.run(Gate(stages_without_pre_undo()).decide(action(), c))
    assert (d.outcome, d.would, d.rule_ids[0]) == (DENY, None, "label.sends")


@pytest.mark.parametrize("name", NAMES)
def test_reasons_are_ids_only(name: str) -> None:
    c = gctx(off(name), focus=TargetInfo(FIELD, "zqxj field"), e1=TargetInfo(BUTTON, "Send zqxj Pay"))
    results = [stage(a, c) for a in (action(), put("zqxj\n"), keys("return"), pick("zqxj Send"),
                                     action(Verb.LOOK, target=None))]  # fmt: skip
    assert any(r.outcome is DENY for r in results)
    for r in results:
        assert all(REASON.fullmatch(x) and "zqxj" not in x for x in r.reasons)
        assert all(rid in LABEL_RULES for rid in r.rule_ids)


def test_pick_item_is_read_with_its_target() -> None:
    c = gctx(off("sends"), e1=TargetInfo(POPUP, "Actions"))
    assert denied(gate(pick("Send"), c), "label.sends")
    assert stage(pick("Archive"), c).outcome is Outcome.ALLOW
