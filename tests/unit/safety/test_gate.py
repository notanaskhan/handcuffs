"""F017: safety gate pipeline skeleton (docs/sprints/F017.md)."""

import asyncio
import contextlib
import json
import re
from typing import Any

import pytest

from hc.core.action import Action, IntentClass, Verb
from hc.core.claims import ClaimRegistry
from hc.core.clock import FakeClock
from hc.safety.gate import Gate, GateContext, GateDecision, GateInputError, Mode, StageResult
from hc.safety.hard_deny import HardDenyStage
from hc.safety.hard_deny import default_rules as hard_rules
from hc.safety.intent import TargetInfo
from hc.safety.stages import AlwaysConfirmStage, default_stages, is_english
from unit.safety.gate_support import (
    AGENT,
    APP,
    OC,
    ROOT,
    Boom,
    Fixed,
    Stub,
    action,
    all_on,
    ctx,
    decide,
    run_stage,
)  # fmt: skip

# ADR 0066: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


def test_most_restrictive_wins() -> None:
    d = decide([Fixed(OC.ALLOW), Fixed(OC.CONFIRM_MUST, "x.must"), Fixed(OC.ALLOW)])
    assert (d.outcome, d.rule_ids) == (OC.CONFIRM_MUST, ("x.must",))
    assert decide([Fixed(OC.CONFIRM_HEADS_UP, "x.heads"), Fixed(OC.ALLOW)]).outcome is OC.CONFIRM_HEADS_UP


def test_deny_anywhere_wins_and_its_rule_id_comes_first() -> None:
    d = decide([Fixed(OC.CONFIRM_MUST, "x.must"), Fixed(OC.DENY, "x.deny"), Fixed(OC.ALLOW)])
    assert (d.outcome, d.rule_ids) == (OC.DENY, ("x.deny", "x.must"))


def test_every_stage_runs_in_order_even_after_a_deny() -> None:
    log: list[str] = []
    decide([Fixed(OC.DENY, "a.deny", name="a", log=log), Fixed(OC.ALLOW, name="b", log=log),
            Fixed(OC.ALLOW, name="c", log=log)])  # fmt: skip
    assert log == ["a", "b", "c"]


def test_rehearsal() -> None:
    reh = ctx(Mode.REHEARSAL)
    d = decide([Fixed(OC.ALLOW)], reh)
    assert (d.outcome, d.would, d.mode) == (OC.REHEARSE, OC.ALLOW, Mode.REHEARSAL)
    assert decide([Fixed(OC.CONFIRM_HEADS_UP, "x.h")], reh).would is OC.CONFIRM_HEADS_UP
    assert decide([Fixed(OC.CONFIRM_MUST, "x.m")], reh).would is OC.CONFIRM_MUST
    assert decide([Fixed(OC.DENY, "x.d")], reh).outcome is OC.DENY
    assert GateContext(resolver=Stub()).mode is Mode.REHEARSAL  # dry-run default


def test_live_keeps_outcomes() -> None:
    d = decide([Fixed(OC.CONFIRM_MUST, "x.m")])
    assert (d.outcome, d.would, d.mode) == (OC.CONFIRM_MUST, None, Mode.LIVE)


def test_decisions_carry_ids_agent_and_app() -> None:
    a = action()
    d = decide([Fixed(OC.ALLOW)], a=a)
    assert (d.action_id, d.agent, d.app) == (a.id, AGENT, APP)
    wire = json.loads((ROOT / "protocol/schema/defs.schema.json").read_text())["$defs"]["decision_id"][
        "pattern"
    ]
    ids = {decide([Fixed(OC.ALLOW)]).decision_id for _ in range(10_000)}
    assert len(ids) == 10_000
    assert all(re.fullmatch(r"dec_[0-9a-f]{24}", i) and re.search(wire, i) for i in ids)


@pytest.mark.parametrize("exc", [RuntimeError("leaked sk-ant-SECRET"), ValueError("x"), MemoryError()])
def test_a_raising_stage_denies_without_recording_its_message(exc: BaseException) -> None:
    d = decide([Fixed(OC.ALLOW), Boom(exc)])
    assert d.outcome is OC.DENY and d.rule_ids[0] == "gate.internal_error"
    assert not any("SECRET" in r for r in d.reasons) and "stage:boom" in d.reasons


@pytest.mark.parametrize("exc", [asyncio.CancelledError(), KeyboardInterrupt(), SystemExit()])
def test_cancellation_and_exits_propagate(exc: BaseException) -> None:
    with pytest.raises(type(exc)):
        decide([Boom(exc)])


@pytest.mark.parametrize(
    "bad",
    [None, "allow", StageResult(OC.REHEARSE, ("x.y",)), StageResult("deny", ("x.y",)),  # type: ignore[arg-type]
     StageResult(OC.DENY, ()), StageResult(OC.CONFIRM_MUST, ("Not A Rule",)), StageResult(OC.DENY, (5,)),  # type: ignore[arg-type]
     StageResult(OC.ALLOW, ["x.y"])],  # type: ignore[arg-type]
)  # fmt: skip
def test_malformed_stage_results_deny(bad: Any) -> None:
    d = decide([lambda a, c: bad])
    assert d.outcome is OC.DENY and d.rule_ids == ("gate.internal_error",)


def test_no_stages_denies() -> None:
    assert decide([]).rule_ids == ("gate.no_stages",)


@pytest.mark.parametrize("a, c", [("tap e1", ctx()), (action(), "ctx"), (None, None)])
def test_bad_input_raises_a_typed_error(a: Any, c: Any) -> None:
    with pytest.raises(GateInputError):
        asyncio.run(Gate([Fixed(OC.ALLOW)]).decide(a, c))


@pytest.mark.parametrize("mode", ["live", True, 1, None])
def test_mode_must_be_a_mode(mode: Any) -> None:
    with pytest.raises(TypeError):
        GateContext(resolver=Stub(), mode=mode)


def test_async_stages_and_fake_clock_elapsed() -> None:
    clock = FakeClock()

    async def slow(a: Action, c: GateContext) -> StageResult:
        clock.advance(7_000_000)
        return StageResult(OC.ALLOW)

    d = asyncio.run(Gate([slow], clock).decide(action(), ctx()))
    assert d.elapsed_ms == 7.0


def test_stages_are_copied() -> None:
    stages: list[Any] = [Fixed(OC.DENY, "x.d")]
    gate = Gate(stages)
    stages.clear()
    assert asyncio.run(gate.decide(action(), ctx())).outcome is OC.DENY


# --- AlwaysConfirmStage ------------------------------------------------------------------------------


PINNED = [
    ("Send", "always_confirm.send"),
    ("Delete", "always_confirm.delete"),
    ("Pay", "always_confirm.spend"),
    ("Quit", "always_confirm.quit"),
]


def with_hard_deny(a: Action, c: GateContext) -> GateDecision:
    """Hard-deny then always-confirm: credential entry is hard-deny's since F187 (ADR 0055, spec S-3)."""
    return asyncio.run(Gate([HardDenyStage(hard_rules()), AlwaysConfirmStage()]).decide(a, c))


def test_typing_into_a_password_field_pins_the_credential_rule() -> None:
    # F187 (ADR 0055): credential entry is never (deny.credential), no longer a card
    d = with_hard_deny(action(Verb.PUT, args={"text": "x"}), ctx(e1=TargetInfo("AXTextField", "Password")))
    assert (d.outcome, d.rule_ids[0]) == (OC.DENY, "deny.credential")
    assert "always_confirm.credential" not in d.rule_ids


@pytest.mark.parametrize(("label", "rule"), PINNED)
def test_always_confirm_rule_ids_are_pinned(label: str, rule: str) -> None:
    d = run_stage(action(), ctx(e1=TargetInfo("AXButton", label)))
    assert (d.outcome, d.rule_ids) == (OC.CONFIRM_MUST, (rule,))


def test_uncertain_cases_share_one_rule_id() -> None:
    # F187 (ADR 0055, H1): an unknown target is an unreadable fact (one tap); an unlabelled icon just runs
    unknown = run_stage(action(), ctx())
    assert (unknown.outcome, unknown.rule_ids) == (OC.CONFIRM_MUST, ("name_floor.unknown",))
    icon = run_stage(action(), ctx(e1=TargetInfo("AXButton", context="none")))
    assert (icon.outcome, icon.rule_ids) == (OC.ALLOW, ())
    assert icon.reasons == ("note:always_confirm.uncertain",)


def test_plain_tap_in_english_is_allowed_and_intent_is_never_trusted() -> None:
    assert run_stage(action(), ctx(e1=TargetInfo("AXButton", "Open", context="none"))).outcome is OC.ALLOW
    lying = action(intent=IntentClass.READ)
    assert run_stage(lying, ctx(e1=TargetInfo("AXButton", "Send"))).outcome is OC.CONFIRM_MUST


@pytest.mark.parametrize("lang", ["fr", "fr-CA", "zh-Hans", "english", "", None, "en-"])
@pytest.mark.parametrize("role", ["AXButton", "AXGroup", "AXStaticText"])
def test_non_english_or_unknown_ui_confirms_every_press(lang: str | None, role: str) -> None:
    # F187 (ADR 0055, L25): a non-English press outside a modal just runs, with a note
    for a in (action(), action(Verb.PICK, args={"item": "Ouvrir"})):
        d = run_stage(a, ctx(lang=lang, e1=TargetInfo(role, "Ouvrir", context="none")))
        assert (d.outcome, d.rule_ids) == (OC.ALLOW, ())
        assert "note:always_confirm.non_english_ui" in d.reasons


@pytest.mark.parametrize("lang", ["en", "en-GB", "en_US", "EN-us"])
def test_english_variants(lang: str) -> None:
    assert is_english(lang)
    assert (
        run_stage(action(), ctx(lang=lang, e1=TargetInfo("AXButton", "Open", context="none"))).outcome
        is OC.ALLOW
    )


def test_reasons_never_carry_screen_text() -> None:
    d = run_stage(action(), ctx(e1=TargetInfo("AXButton", "Send zqxj-unique")))
    assert all("zqxj" not in r for r in d.reasons)


def test_default_stages_and_a_context_with_todays_fields() -> None:
    bare = asyncio.run(
        Gate(default_stages()).decide(action(), GateContext(resolver=Stub(), ui_language="en"))
    )
    assert (bare.outcome, bare.rule_ids[0]) == (OC.DENY, "deny.secure_field")  # unknown target: fail closed
    claims = ClaimRegistry()
    claims.claim(AGENT, APP)
    c = GateContext(
        resolver=Stub(e1=TargetInfo("AXButton", "Open", context="none")),
        ui_language="en",
        allowed_apps=(APP,),
        claims=claims,
        labels=all_on(),
    )
    assert asyncio.run(Gate(default_stages()).decide(action(), c)).outcome is OC.REHEARSE


# --- non-English presses and typing via keys and put (security review) -------------------------------


@pytest.mark.parametrize("lang", ["fr", None])
@pytest.mark.parametrize("label", ["Supprimer", "Envoyer"])
def test_space_on_a_focused_button_in_a_non_english_ui_confirms(lang: str | None, label: str) -> None:
    c = ctx(lang=lang, focus=TargetInfo("AXButton", label, context="none"))
    d = run_stage(action(Verb.KEYS, None, args={"combo": "space"}), c)
    # F187 (L25): just runs, with a note; F188 H1: a send word in any language is one send tap
    want = (OC.CONFIRM_MUST, ("always_confirm.send",)) if label == "Envoyer" else (OC.ALLOW, ())
    assert (d.outcome, d.rule_ids) == want
    assert "note:always_confirm.non_english_ui" in d.reasons
    english = ctx(focus=TargetInfo("AXButton", "Open", context="none"))
    assert run_stage(action(Verb.KEYS, None, args={"combo": "space"}), english).outcome is OC.ALLOW


@pytest.mark.parametrize(
    ("label", "rule"),
    [
        ("Mot de passe", "always_confirm.non_english_field"),
        ("Kennwort", "always_confirm.non_english_field"),
        ("Code de vérification", "always_confirm.non_english_field"),
        ("Пароль", "always_confirm.uncertain"),  # unreadable to the keyword sets in any UI language
    ],
)
def test_typing_in_a_non_english_ui_confirms(label: str, rule: str) -> None:
    field = TargetInfo("AXTextField", label)
    # F187 (L25): just runs with a note (the dispatcher still redacts the text by the note)
    d = run_stage(action(Verb.PUT, args={"text": "123456"}), ctx(lang="fr", e1=field))
    assert (d.outcome, d.rule_ids) == (OC.ALLOW, ()) and f"note:{rule}" in d.reasons
    keys = run_stage(action(Verb.KEYS, None, args={"combo": "1"}), ctx(lang=None, focus=field))
    assert (keys.outcome, keys.rule_ids) == (OC.ALLOW, ()) and f"note:{rule}" in keys.reasons


@pytest.mark.parametrize("combo", ["a", "1", "cmd+v"])
@pytest.mark.parametrize("label", ["Password", "Verification code", "Card number"])
def test_typing_by_keys_into_a_credential_field_confirms_in_english(combo: str, label: str) -> None:
    c = ctx(focus=TargetInfo("AXTextField", label))
    d = with_hard_deny(action(Verb.KEYS, None, args={"combo": combo}), c)
    assert (d.outcome, d.rule_ids[0]) == (OC.DENY, "deny.credential")  # F187: never, not a card


def test_gate_timeout_is_validated_and_a_swallowed_timeout_still_denies() -> None:
    for bad in (None, float("inf"), float("nan"), 0, -1, True):
        with pytest.raises(ValueError):
            Gate([], stage_timeout_s=bad)  # type: ignore[arg-type]

    async def stubborn(a: Action, c: GateContext) -> StageResult:
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.sleep(1)
        return StageResult(OC.ALLOW)

    d = asyncio.run(Gate([stubborn], stage_timeout_s=0.01).decide(action(), ctx()))
    assert d.outcome is OC.DENY and d.reasons == ("stage:function:timeout",)
    note = TargetInfo("AXTextField", "Title")
    assert run_stage(action(Verb.PUT, args={"text": "hi"}), ctx(e1=note)).outcome is OC.ALLOW
