"""F186: every other stage still applies on the search path (contract § 3 step 11), reasons carry only our own
ids (step 16), and the card wording rules (R2-7)."""

import logging
from dataclasses import replace
from typing import Any

import pytest

from hc.core.action import Action
from hc.safety.gate import REASON, GateContext, Mode, Outcome, StageResult
from hc.safety.risk import RiskStage
from hc.safety.risk import default_rules as risk_rules
from hc.safety.search_return import SEARCH_RETURN
from hc.safety.stages import default_stages
from unit.safety.search_support import (
    FIXTURE,
    View,
    context,
    decide,
    judge,
    keys,
    search,
    short,
)


def test_non_latin_label_asks() -> None:
    assert short(judge(search(label="検索"))) == ("confirm_must", ("always_confirm.uncertain",))


def test_german_ui_asks_for_a_native_search_field() -> None:
    assert short(judge(search(), ui="de")) == ("confirm_must", ("always_confirm.non_english_field",))


def test_unknown_ui_asks_for_a_native_search_field() -> None:
    assert short(judge(search(), ui=None)) == ("confirm_must", ("always_confirm.non_english_field",))


def test_private_mode_with_another_app_denies() -> None:
    d = decide(keys(), context(View(search()), private=FIXTURE))
    assert d.outcome is Outcome.DENY
    assert any(r.startswith("deny.private") or "private" in r for r in d.rule_ids), d.rule_ids


@pytest.mark.parametrize("bundle", ["com.apple.systempreferences", "dev.handcuffs.client"])
def test_hard_deny_targets_deny(bundle: str) -> None:
    d = judge(search(), bundle=bundle)
    assert d.outcome is Outcome.DENY
    assert any(r.startswith("deny.") for r in d.rule_ids)


def test_self_bundle_denies() -> None:
    ctx = replace(context(View(search()), bundle=FIXTURE), self_bundle_ids=frozenset({FIXTURE}))
    assert decide(keys(bundle=FIXTURE), ctx).outcome is Outcome.DENY


def test_risk_stage_still_called_and_its_confirm_shown() -> None:
    calls: list[Action] = []

    def check(action: Action, ctx: GateContext, heuristic: StageResult) -> StageResult:
        calls.append(action)
        return StageResult(Outcome.CONFIRM_MUST, ("risk.unsure",), ("risk:unclassified",))

    stages: list[Any] = [RiskStage(risk_rules(), check=check) if isinstance(s, RiskStage) else s
                         for s in default_stages() if type(s).__name__ != "PreUndoTypingStage"]  # fmt: skip
    d = decide(keys(), context(View(search())), stages)
    assert len(calls) == 1
    assert d.outcome is Outcome.CONFIRM_MUST
    assert "risk.unsure" in d.rule_ids


def test_modal_row_elsewhere_still_adds_grant() -> None:
    d = judge(search(), modal=True)
    assert short(d) == ("confirm_must", ("always_confirm.grant",))


CANARIES = {"label": "CANARYlabel42", "value": "CANARYvalue42", "near": "CANARYnear42"}


@pytest.mark.parametrize("mode", [Mode.LIVE, Mode.REHEARSAL])
@pytest.mark.parametrize("in_web", [False, True])
def test_canary_never_in_reasons_or_logs(mode: Mode, in_web: bool, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    focus = search(in_web=in_web, **CANARIES)
    d = decide(keys(bundle=FIXTURE), replace(context(View(focus), bundle=FIXTURE), mode=mode))
    blob = repr((d.rule_ids, d.reasons)) + caplog.text
    assert "CANARY" not in blob
    assert all(REASON.fullmatch(r) for r in d.reasons)
    assert (SEARCH_RETURN in d.reasons) is in_web  # an allow carries no reasons; the in-page card does
