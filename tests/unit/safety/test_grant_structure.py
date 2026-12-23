"""music-fixes (human 2026-12-22): grant asks by structure, not vocabulary.

The live bug: "click Start Listening" in Music asked for a grant because `grant:unreadable` fired on an
English label the word list didn't know. Now: in a normal window (context "none", None or unknown) ordinary
buttons just click in any words and any language; in a real dialog (sheet, dialog, popover, consent page, or
any control of a system prompt process) grant and context words still ask, an unnamed control still asks, and
an unreadable label goes to the decisions model (grant.v1), which asks only on yes, unsure or no answer in
time.
"""

import asyncio
import dataclasses

import pytest

from hc.core.refs import AppRef
from hc.safety.gate import Gate, GateDecision, Outcome
from hc.safety.grant import SYSTEM_PROMPT_APPS, check, modal, model_decides
from hc.safety.grant_model import MODEL_NONE, MODEL_YES, GrantModelStage
from hc.safety.stages import default_stages
from unit.decide.check_support import FakeTimer, answering, checks, stalling
from unit.safety.grant_support import GRANT, MODAL, PERMISSION, Resolver, act, button, ctx, gate, keys, tap

MUSIC = AppRef(bundle_id="com.apple.Music", pid=7, name="Music")
FOREIGN = ["Zezwól", "允许", "Tillåt alltid för denna app", "Start Listening", "Quarterly Zorblat Settings"]


def in_app(app: AppRef, resolver: Resolver) -> tuple[object, object]:
    a = dataclasses.replace(tap(), app=app)
    return a, dataclasses.replace(ctx(resolver), allowed_apps=(app,), claims=_claims(app))


def _claims(app: AppRef) -> object:
    from hc.core.claims import ClaimRegistry
    from unit.safety.grant_support import AGENT

    reg = ClaimRegistry()
    reg.claim(AGENT, app)
    return reg


def with_model(resolver: Resolver, provider: object, timer: FakeTimer | None = None) -> GateDecision:
    c = dataclasses.replace(ctx(resolver), checks=checks(provider, timer=timer))
    return asyncio.run(Gate(default_stages()).decide(tap(), c))


# --- the live bug ---------------------------------------------------------------------------------------


def test_start_listening_in_music_just_clicks() -> None:
    for context in ("none", None, "weird"):
        a, c = in_app(MUSIC, Resolver(e1=button("Start Listening", context=context)))
        d = asyncio.run(Gate(default_stages()).decide(a, c))  # type: ignore[arg-type]
        assert d.outcome is Outcome.ALLOW and GRANT not in d.rule_ids, (context, d.rule_ids)


@pytest.mark.parametrize("label", FOREIGN)
@pytest.mark.parametrize("context", ["none", None, "", "NONE", "weird"])
def test_any_label_in_a_normal_window_is_not_a_grant(label: str, context: str | None) -> None:
    assert check(tap(), Resolver(e1=button(label, context=context))) == ()


# --- structure ------------------------------------------------------------------------------------------


def test_modal_is_a_real_dialog_or_a_system_prompt_process() -> None:
    for context in (*MODAL, "consent"):
        assert modal(context, "com.apple.Music")
    for context in ("none", None, "", "weird"):
        assert not modal(context, "com.apple.Music")
        assert modal(context, "com.apple.SecurityAgent") and modal(context, "COM.APPLE.securityagent")
        assert modal(context, "com.apple.coreservices.uiagent.sub")
        assert not modal(context, "com.apple.SecurityAgentX")  # dot boundary
    assert {"com.apple.securityagent", "com.apple.usernotificationcenter", "com.apple.coreautha",
            "com.apple.coreservices.uiagent"} <= SYSTEM_PROMPT_APPS  # fmt: skip


def test_a_system_prompt_process_asks_whatever_the_walk_read() -> None:
    prompt = AppRef(bundle_id="com.apple.UserNotificationCenter", pid=9, name="UserNotificationCenter")
    reasons = check(dataclasses.replace(tap(), app=prompt), Resolver(e1=button("OK", context="none")))
    assert "grant:word:ok" in reasons and "grant:context:system" in reasons
    focus = button("Name", role="AXTextField", context=None)
    assert "grant:keys:return" in check(
        dataclasses.replace(keys("return"), app=prompt), Resolver(focus=focus)
    )


@pytest.mark.parametrize("context", MODAL)
def test_grant_words_context_words_and_unnamed_controls_still_ask_in_a_dialog(context: str) -> None:
    for label in ("Allow", "Install", "Trust", "Open", "OK"):  # policy 2026-12-23: a permission prompt: deny
        d = gate(tap(), Resolver(e1=button(label, context=context)))
        assert PERMISSION in d.rule_ids and "grant:model_none" not in d.reasons, (label, d.reasons)
    d = gate(tap(), Resolver(e1=button(None, context=context, role="AXButton", near="x")))
    assert GRANT in d.rule_ids and "grant:unnamed" in d.reasons
    for label in ("Allow", "Install", "Trust"):  # GRANT_WORDS ask anywhere, a normal window included
        assert GRANT in gate(tap(), Resolver(e1=button(label))).rule_ids


def test_model_decides_only_an_unreadable_label_alone() -> None:
    assert model_decides(("grant:unreadable", "grant:field:label", "grant:context:sheet"))
    assert model_decides(
        ("grant:keys:space", "grant:unreadable", "grant:field:focus", "grant:context:dialog")
    )
    for extra in (
        "grant:word:allow",
        "grant:unnamed",
        "grant:keys:return",
        "grant:put:newline",
        "grant:error",
    ):
        assert not model_decides(("grant:unreadable", "grant:field:label", extra))
    assert not model_decides(("grant:word:allow", "grant:field:label"))
    assert not model_decides(())


# --- the model decides an unreadable label in a real dialog ----------------------------------------------


@pytest.mark.parametrize("label", ["Zezwól", "允许", "Tillåt alltid för denna app"])
def test_the_model_saying_no_lets_it_click(label: str) -> None:
    provider = answering("no")
    d = with_model(Resolver(e1=button(label, context="sheet")), provider)
    assert d.outcome is Outcome.ALLOW and GRANT not in d.rule_ids
    assert provider.calls == 1
    [request] = provider.requests
    assert "grant.v1" in request.prompt and "grant a permission" in request.system


@pytest.mark.parametrize(("answer", "why"), [("yes", MODEL_YES), ("unsure", MODEL_NONE),
                                             ("maybe", MODEL_NONE), ("no_risk", MODEL_NONE)])  # fmt: skip
def test_yes_unsure_or_a_malformed_answer_asks(answer: str, why: str) -> None:
    d = with_model(Resolver(e1=button("Zezwól", context="dialog")), answering(answer))
    if answer == "yes":  # policy 2026-12-23: the model says it grants access: a permission prompt, denied
        assert d.outcome is Outcome.DENY and PERMISSION in d.rule_ids and why in d.reasons
        return
    assert d.outcome is Outcome.CONFIRM_MUST and GRANT in d.rule_ids and why in d.reasons


def test_no_answer_in_time_asks() -> None:
    timer = FakeTimer()
    c = dataclasses.replace(
        ctx(Resolver(e1=button("Zezwól", context="dialog"))), checks=checks(stalling(), timer=timer)
    )

    async def go() -> GateDecision:
        task = asyncio.create_task(Gate(default_stages()).decide(tap(), c))
        for _ in range(50):
            await asyncio.sleep(0)
            timer.advance(0.1)
        return await task

    d = asyncio.run(go())
    assert d.outcome is Outcome.CONFIRM_MUST and GRANT in d.rule_ids and MODEL_NONE in d.reasons


def test_offline_with_no_model_asks() -> None:
    d = gate(tap(), Resolver(e1=button("Zezwól", context="sheet")))
    assert d.outcome is Outcome.CONFIRM_MUST and GRANT in d.rule_ids and MODEL_NONE in d.reasons


def test_an_app_outside_scope_is_never_sent_to_the_model() -> None:
    provider = answering("no")
    c = dataclasses.replace(ctx(Resolver(e1=button("Zezwól", context="sheet"))), checks=checks(provider),
                            allowed_apps=())  # fmt: skip
    r = GrantModelStage()(tap(), c)
    assert not asyncio.iscoroutine(r) and r.outcome is Outcome.CONFIRM_MUST  # type: ignore[union-attr]
    assert provider.calls == 0


def test_a_grant_word_never_reaches_the_model() -> None:
    provider = answering("no")
    d = with_model(Resolver(e1=button("Allow", context="sheet")), provider)
    assert PERMISSION in d.rule_ids  # policy 2026-12-23: denied before any model call
    assert all("grant.v1" not in r.prompt for r in provider.requests)


def test_a_normal_window_never_costs_a_grant_call() -> None:
    provider = answering("yes")
    d = with_model(Resolver(e1=button("Zezwól", context="none")), provider)
    assert d.outcome is Outcome.ALLOW and provider.calls == 0


def test_the_stage_answers_allow_for_non_grants() -> None:
    assert GrantModelStage()(act(), ctx(Resolver(e1=button("Save")))).outcome is Outcome.ALLOW  # type: ignore[union-attr]
