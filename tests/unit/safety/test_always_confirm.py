"""F038: always-confirm rules (docs/sprints/F038.md, rev 2)."""

import asyncio
import json
from typing import Any

import pytest

from hc.act.dispatcher import Dispatcher
from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, Mode, Outcome
from hc.safety.intent import LINE_BREAKS, TEXT_MAX, TargetInfo
from hc.safety.stages import ALWAYS_CONFIRM_RULES, AlwaysConfirmStage
from unit.safety.gate_support import all_on
from unit.safety.stage_support import stages_without_pre_undo

# ADR 0066: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


AGENT = AgentRef(id=AgentId("agt_1"), name="Ada")
APP = AppRef(bundle_id="com.apple.Notes", pid=1, name="Notes")
# A standard document window (F137: context "none"); e10 is a consent button in the same window.
TARGETS = {
    "send": TargetInfo("AXButton", "Send", context="none"),
    "delete": TargetInfo("AXButton", "Delete", context="none"),
    "pay": TargetInfo("AXButton", "Pay", context="none"),
    "open": TargetInfo("AXButton", "Open", context="none"),
    "title": TargetInfo("AXTextField", "Title", context="none"),
    "password": TargetInfo("AXTextField", "Password", context="none"),
    "blank": TargetInfo("AXTextField", context="none"),
    "cyrillic": TargetInfo("AXTextField", "Заголовок", context="none"),
    "allow": TargetInfo("AXButton", "Allow", context="none"),
}
FOCUS = TargetInfo("AXTextField", "Title", context="none")


class Stub:
    def resolve(self, ref: str) -> TargetInfo | None:
        return TARGETS.get({"e1": "send", "e2": "delete", "e3": "pay", "e4": "open", "e5": "title",
                            "e6": "password", "e7": "blank", "e8": "cyrillic",
                            "e10": "allow"}.get(ref, ""))  # fmt: skip

    def focused(self) -> TargetInfo:
        return FOCUS

    def grant_view(self) -> bool:
        return False  # no sheet, dialog, popover or consent row in this window


def act(verb: Verb, target: str | None = None, **args: Any) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=APP, verb=verb, target=target, args=args,
                  turn=TurnId("trn_1"), line_no=1)  # fmt: skip


def held() -> ClaimRegistry:
    """Gate-level rows need the agent to hold the app's claim, or scope denies first (F041)."""
    claims = ClaimRegistry()
    claims.claim(AGENT, APP)
    return claims


def ctx(mode: Mode = Mode.LIVE, lang: str = "en") -> GateContext:
    return GateContext(resolver=Stub(), mode=mode, ui_language=lang, allowed_apps=(APP,), claims=held(),
                       labels=all_on(AGENT))  # fmt: skip


def stage(a: Action, lang: str = "en") -> tuple[Outcome, tuple[str, ...]]:
    r = AlwaysConfirmStage()(a, ctx(lang=lang))
    return r.outcome, r.rule_ids


CLASS_TABLE = [
    (act(Verb.TAP, "e1"), "always_confirm.send"),
    (act(Verb.TAP, "e2"), "always_confirm.delete"),
    (act(Verb.KEYS, combo="cmd+q"), "always_confirm.quit"),
    (act(Verb.TAP, "e3"), "always_confirm.spend"),
    (act(Verb.TAP, "e10"), "always_confirm.grant"),
]
CREDENTIAL = act(Verb.PUT, "e6", text="hunter2", at="end")  # F187 (ADR 0055): never, not a card


def test_credential_entry_is_never_a_card_but_deny_credential() -> None:
    assert stage(CREDENTIAL) == (Outcome.DENY, ("deny.credential",))  # hard-deny's rule, denied here too
    for mode in (Mode.LIVE, Mode.REHEARSAL):
        d = asyncio.run(Gate(stages_without_pre_undo()).decide(CREDENTIAL, ctx(mode)))
        assert (d.outcome, d.rule_ids[0]) == (Outcome.DENY, "deny.credential")
        assert "always_confirm.credential" not in d.rule_ids


@pytest.mark.parametrize(("action", "rule"), CLASS_TABLE)
def test_each_intent_class_confirms_with_its_rule(action: Action, rule: str) -> None:
    assert stage(action) == (Outcome.CONFIRM_MUST, (rule,))
    d = asyncio.run(Gate(stages_without_pre_undo()).decide(action, ctx()))
    assert (d.outcome, d.rule_ids[0]) == (Outcome.CONFIRM_MUST, rule)


@pytest.mark.parametrize("brk", [*sorted(LINE_BREAKS), "\r\n"])
def test_every_line_break_in_typed_text_confirms(brk: str) -> None:
    # F187 (L24): a line break in a single-line field is judged like keys return: the one send rule
    assert stage(act(Verb.PUT, "e5", text=f"a{brk}b", at="end")) == (
        Outcome.CONFIRM_MUST, ("always_confirm.send",)
    )  # fmt: skip


def test_a_break_past_the_text_cap_is_still_seen() -> None:
    _, rules = stage(act(Verb.PUT, "e5", text="a" * (TEXT_MAX + 5) + "\n", at="end"))
    assert "always_confirm.send" in rules


def test_single_line_put_in_a_plain_field_is_allowed() -> None:
    assert stage(act(Verb.PUT, "e5", text="hello", at="end")) == (Outcome.ALLOW, ())
    d = asyncio.run(
        Gate(stages_without_pre_undo()).decide(
            act(Verb.PUT, "e5", text="hello", at="end"), ctx(Mode.REHEARSAL)
        )
    )
    assert (d.outcome, d.would) == (Outcome.REHEARSE, Outcome.ALLOW)


def test_int_text_is_treated_as_text() -> None:
    assert stage(act(Verb.PUT, "e5", text=12345, at="end")) == (Outcome.ALLOW, ())


def test_non_english_field_text_is_redacted_by_the_dispatcher() -> None:
    lines: list[str] = []
    french = ctx(Mode.REHEARSAL, lang="fr")
    gate = Gate(stages_without_pre_undo())
    asyncio.run(Dispatcher(gate, emit=lines.append, stopped=lambda: False).dispatch(
        act(Verb.PUT, "e5", text="motdepasse1", at="end"), french))  # fmt: skip
    assert "motdepasse1" not in "".join(lines) and "<redacted 11 chars>" in lines[0]


def test_combinations_are_pinned() -> None:
    # F187 (ADR 0055): credential is hard-deny's; uncertain and non-English are notes, never cards
    assert stage(act(Verb.PUT, "e6", text="a\nb", at="end"))[1] == ("deny.credential",)
    for target, lang in (("e7", "en"), ("e5", "fr")):
        assert stage(act(Verb.PUT, target, text="a\nb", at="end"), lang=lang)[1] == ("always_confirm.send",)


def test_credential_with_newline_is_still_redacted_by_the_dispatcher() -> None:
    lines: list[str] = []
    gate = Gate(stages_without_pre_undo())
    asyncio.run(Dispatcher(gate, emit=lines.append, stopped=lambda: False).dispatch(
        act(Verb.PUT, "e6", text="s3cret\nline", at="end"), ctx(Mode.REHEARSAL)))  # fmt: skip
    assert "s3cret" not in "".join(lines) and "<redacted 11 chars>" in lines[0]
    assert json.loads(lines[1])["rule_ids"][0] == "deny.credential"  # F187: never, not a card


@pytest.mark.parametrize(("action", "rule"), CLASS_TABLE)
def test_rehearsal_reports_would_ask(action: Action, rule: str) -> None:
    d = asyncio.run(Gate(stages_without_pre_undo()).decide(action, ctx(Mode.REHEARSAL)))
    assert (d.outcome, d.would) == (Outcome.REHEARSE, Outcome.CONFIRM_MUST)
    lines: list[str] = []
    asyncio.run(
        Dispatcher(Gate(stages_without_pre_undo()), emit=lines.append, stopped=lambda: False).dispatch(
            action, ctx(Mode.REHEARSAL)
        )
    )
    assert lines[0].removesuffix("  (Live: blocked until undo is ready)").endswith("(would ask you first)")


BROAD = [a for a, _ in CLASS_TABLE] + [
    CREDENTIAL,
    act(Verb.PUT, "e5", text="a\nb", at="end"),
    act(Verb.PUT, "e7", text="x", at="end"),
    act(Verb.PUT, "e8", text="x", at="end"),
    act(Verb.TAP, "e4"),
    act(Verb.TAP, "e9"),
    act(Verb.SCROLL, "e4", direction="down", amount=1),
    act(Verb.SAY, text="hi"),
]


def test_rule_set_both_directions() -> None:
    seen: set[str] = set()
    for a in BROAD:
        for lang in ("en", "fr"):
            seen.update(stage(a, lang)[1])
    seen.update(stage(act(Verb.TAP, "e4"), "fr")[1])
    # F187 (H1): the stage also asks with the name floor's ids for facts it couldn't read (e9 unresolved)
    assert seen <= ALWAYS_CONFIRM_RULES | {"name_floor.unknown", "name_floor.oversized", "deny.credential"}
    assert seen >= ALWAYS_CONFIRM_RULES, ALWAYS_CONFIRM_RULES - seen
