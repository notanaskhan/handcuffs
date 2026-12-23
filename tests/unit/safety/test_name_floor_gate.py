"""F039: name floor through the full gate (docs/sprints/F039.md, rev 2)."""

import asyncio
from typing import Any

import pytest

from hc.core.action import Action, IntentClass, Verb
from hc.core.claims import ClaimRegistry
from hc.safety.fence_text import FenceTextStage
from hc.safety.focus_change import FocusChangeStage
from hc.safety.gate import REASON, RULE_ID, Gate, GateContext, GateDecision, Mode, Outcome
from hc.safety.grant_model import GrantModelStage
from hc.safety.hard_deny import HardDenyStage
from hc.safety.intent import Classification, TargetInfo
from hc.safety.label_stage import LabelStage
from hc.safety.name_floor import NameFloorStage
from hc.safety.policy_stage import PolicyStage
from hc.safety.private_mode import PrivateModeStage
from hc.safety.return_model import ReturnModelStage
from hc.safety.risk import RiskStage
from hc.safety.risk_model import RiskModelStage
from hc.safety.scope import ScopeStage
from hc.safety.stages import AlwaysConfirmStage, default_stages
from unit.safety.gate_support import AGENT, APP, Fixed, Stub, action, all_on

BUTTON = "AXButton"


def gctx(
    mode: Mode = Mode.LIVE, lang: str | None = "en", focus: TargetInfo | None = None, **targets: TargetInfo
) -> GateContext:
    reg = ClaimRegistry()
    reg.claim(AGENT, APP)
    return GateContext(
        resolver=Stub(focus, **targets),
        mode=mode,
        ui_language=lang,
        allowed_apps=(APP,),
        claims=reg,
        labels=all_on(),
    )


def gate(a: Action, c: GateContext, extra: tuple[Any, ...] = ()) -> GateDecision:
    return asyncio.run(Gate([*default_stages(), *extra]).decide(a, c))


def _navigate(calls: list[object]) -> Any:
    def navigate(cmd: object, resolver: object) -> Classification:
        calls.append(cmd)
        return Classification(IntentClass.NAVIGATE, False, ("verb:tap",))

    return navigate


@pytest.fixture
def wrong_classifier(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """The classifier is wrong on purpose: it calls everything plain navigation."""
    calls: list[object] = []
    monkeypatch.setattr("hc.safety.stages.classify", _navigate(calls))
    return calls


@pytest.fixture
def forced(monkeypatch: pytest.MonkeyPatch, wrong_classifier: list[object]) -> list[object]:
    """The classifier and always-confirm's send-word reading (F188 H1) are both wrong on purpose, so only the
    floor is left to read the name."""
    monkeypatch.setattr("hc.safety.send.check", lambda action, ctx: ())
    return wrong_classifier


def test_default_stage_order_ends_with_the_floor() -> None:
    order = [
        HardDenyStage,
        FenceTextStage,
        PolicyStage,
        LabelStage,
        ScopeStage,
        # F063: PreUndoTypingStage (F062's temporary guard) is gone
        PrivateModeStage,
        FocusChangeStage,  # F053
        AlwaysConfirmStage,
        GrantModelStage,  # music-fixes: an unreadable label in a real dialog
        ReturnModelStage,  # return-smart (ADR 0072): a Return the structure can't place
        RiskStage,
        NameFloorStage,
        RiskModelStage,  # F187 (ADR 0055 § 5): the model runs last, only after a card
    ]
    assert [type(s) for s in default_stages()] == order


def test_floor_confirms_when_the_classifier_says_navigate(forced: list[object]) -> None:
    d = gate(action(), gctx(e1=TargetInfo(BUTTON, "Send now")))
    assert forced, "the stub classifier was not used"
    assert d.outcome is Outcome.CONFIRM_MUST
    assert d.rule_ids == ("name_floor.send",)
    assert not any(r.startswith("always_confirm.") for r in d.rule_ids)


def test_plain_button_still_allows(forced: list[object]) -> None:
    assert gate(action(), gctx(e1=TargetInfo(BUTTON, "Open", context="none"))).outcome is Outcome.ALLOW


def test_keys_space_on_a_pay_button(forced: list[object]) -> None:
    a = action(Verb.KEYS, target=None, args={"combo": "space"})
    d = gate(a, gctx(focus=TargetInfo(BUTTON, "Pay")))
    # F188: space presses the focused button, so the money reading adds the spend tap beside the floor's
    assert (d.outcome, d.rule_ids) == (Outcome.CONFIRM_MUST, ("always_confirm.spend", "name_floor.pay"))


def test_keys_return_on_a_send_button() -> None:
    a = action(Verb.KEYS, target=None, args={"combo": "return"})
    d = gate(a, gctx(focus=TargetInfo(BUTTON, "Send")))
    assert d.outcome is Outcome.CONFIRM_MUST and "name_floor.send" in d.rule_ids


def test_label_button_with_near_send(forced: list[object]) -> None:
    d = gate(action(), gctx(e1=TargetInfo(BUTTON, "Button", near="Send", context="sheet")))
    # F187 (M2/M6): in a modal the unnamed control is also a grant (grant:unnamed); music-fixes: unset is not
    assert (d.outcome, d.rule_ids) == (Outcome.CONFIRM_MUST, ("always_confirm.grant", "name_floor.send"))
    plain = gate(action(), gctx(e1=TargetInfo(BUTTON, "Button", near="Send", context="none")))
    assert (plain.outcome, plain.rule_ids) == (Outcome.CONFIRM_MUST, ("name_floor.send",))


def test_the_floor_never_lowers_a_deny() -> None:
    d = gate(action(), gctx(e1=TargetInfo(BUTTON, "Send", secure=True)))
    assert (d.outcome, d.rule_ids[0]) == (Outcome.DENY, "deny.secure_field")


def test_existing_always_confirm_id_still_comes_first() -> None:
    d = gate(action(), gctx(e1=TargetInfo(BUTTON, "Send")))
    assert d.outcome is Outcome.CONFIRM_MUST
    assert d.rule_ids == ("always_confirm.send", "name_floor.send")


def test_rehearsal_reports_would_confirm(forced: list[object]) -> None:
    d = gate(action(), gctx(Mode.REHEARSAL, e1=TargetInfo(BUTTON, "Send now")))
    assert (d.outcome, d.would) == (Outcome.REHEARSE, Outcome.CONFIRM_MUST)
    assert "name_floor.send" in d.rule_ids


def test_a_later_allow_stage_cannot_lower_it(forced: list[object]) -> None:
    d = gate(action(), gctx(e1=TargetInfo(BUTTON, "Send now")), (Fixed(Outcome.ALLOW),))
    assert (d.outcome, d.rule_ids) == (Outcome.CONFIRM_MUST, ("name_floor.send",))


def test_ids_only_at_gate_level(forced: list[object]) -> None:
    d = gate(action(), gctx(e1=TargetInfo(BUTTON, "Send to Bob")))
    assert all(RULE_ID.fullmatch(r) for r in d.rule_ids)
    assert all(REASON.fullmatch(r) for r in d.reasons)
    assert not any("bob" in x for x in d.rule_ids + d.reasons)


def test_german_ui_with_a_wrong_classifier_still_taps_send(wrong_classifier: list[object]) -> None:
    # F188 H1 (human decision 2026-12-21) supersedes F187's residual 3 for sends: the send-word reading is
    # independent of the classifier, so "Senden" taps send outside a modal too; the floor stays English-only
    d = gate(action(), gctx(lang="de", e1=TargetInfo(BUTTON, "Senden", context="none")))
    assert (d.outcome, d.rule_ids) == (Outcome.CONFIRM_MUST, ("always_confirm.send",))
    assert "send:press" in d.reasons and "note:always_confirm.non_english_ui" in d.reasons
    modal = gate(action(), gctx(lang="de", e1=TargetInfo(BUTTON, "Senden", context="sheet")))
    assert modal.outcome is Outcome.CONFIRM_MUST and "always_confirm.grant" in modal.rule_ids


def test_german_ui_with_the_real_classifier_confirms() -> None:
    d = gate(action(), gctx(lang="de", e1=TargetInfo(BUTTON, "Senden")))
    assert d.outcome is Outcome.CONFIRM_MUST


def test_floor_ignores_ui_language(forced: list[object]) -> None:
    d = gate(action(), gctx(lang="fr", e1=TargetInfo(BUTTON, "Send")))
    assert d.outcome is Outcome.CONFIRM_MUST
    assert "name_floor.send" in d.rule_ids


def test_non_latin_label_relies_on_always_confirm() -> None:
    # F187: in a modal an unreadable label is a grant (grant:unreadable; music-fixes: offline, no model asks);
    # F188 H1: "Отправить" is a send word, so it is a send tap inside and outside a modal; never a floor id
    d = gate(action(), gctx(e1=TargetInfo(BUTTON, "Отправить", context="dialog")))
    assert d.outcome is Outcome.CONFIRM_MUST
    assert "always_confirm.grant" in d.rule_ids and "grant:unreadable" in d.reasons
    assert "always_confirm.send" in d.rule_ids
    assert not any(r.startswith("name_floor.") for r in d.rule_ids)
    plain = gate(action(), gctx(e1=TargetInfo(BUTTON, "Отправить", context="none")))
    assert (plain.outcome, plain.rule_ids) == (Outcome.CONFIRM_MUST, ("always_confirm.send",))
    unread = gate(action(), gctx(e1=TargetInfo(BUTTON, "Открыть", context="none")))  # "Open": just runs
    assert (unread.outcome, unread.rule_ids) == (Outcome.ALLOW, ())
    assert "note:always_confirm.uncertain" in unread.reasons
