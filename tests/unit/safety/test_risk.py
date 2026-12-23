"""F045: risk stage v1, offline heuristics (docs/sprints/F045.md, rev 2): outcomes and soft-fail."""

import asyncio
import inspect
import time
from typing import Any

import pytest

import hc.safety.risk as risk
from hc.core.action import Action, Verb
from hc.core.ids import ActionId
from hc.core.refs import AppRef
from hc.safety.gate import STAGE_TIMEOUT_S, Gate, Mode, Outcome, StageResult
from hc.safety.hard_deny import EXEMPT
from hc.safety.intent import TargetInfo
from hc.safety.name_floor import FLOOR_WORDS
from hc.safety.risk import (
    ERROR,
    HIGH_RISK_APP,
    MODEL_TIMEOUT_S,
    PASSWORD_MANAGER,
    REVERSIBLE,
    RISK_RULES,
    SELECT_ALL_ERASE,
    UNSURE,
    RiskStage,
)
from unit.safety.risk_support import (
    AREA,
    BUTTON,
    CALC,
    HIGH_RISK,
    MAIL,
    NOTES,
    PASSWORD_MANAGERS,
    T1,
    TERMINAL,
    TEXTEDIT,
    A,
    Stub,
    act,
    ctx,
    decide,
    keys,
    new_gate,
    stage,
)

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


MUST, HEADS_UP, ALLOW = Outcome.CONFIRM_MUST, Outcome.CONFIRM_HEADS_UP, Outcome.ALLOW
# F187 (ADR 0055): reversible changes and unsure just run, with a note reason and no rule id.
REVERSIBLE_NOTE = StageResult(ALLOW, (), (f"note:{REVERSIBLE}",))
UNSURE_NOTE = StageResult(ALLOW, (), (f"note:{UNSURE}",))


# --- reversible changes in mail and productivity apps: a note since F187 (was a heads-up) ---------------


@pytest.mark.parametrize("label", ["Archive", "Move", "Mark as Read", "Flag", "Snooze", "ARCHIVE"])
def test_reversible_words_in_mail_just_run_with_a_note(label: str) -> None:
    r = stage()(act(app=MAIL), ctx(MAIL, e1=TargetInfo("AXButton", label)))
    assert r == REVERSIBLE_NOTE


@pytest.mark.parametrize("role", ["AXCheckBox"])
def test_toggles_in_productivity_apps_just_run_with_a_note(role: str) -> None:
    r = stage()(act(app=NOTES), ctx(NOTES, e1=TargetInfo(role, "Pinned")))
    assert r == REVERSIBLE_NOTE


def test_pick_item_counts_as_the_name() -> None:
    a = act(Verb.PICK, app=MAIL, item="Archive")
    r = stage()(a, ctx(MAIL, e1=TargetInfo("AXPopUpButton", "Actions")))
    assert r == REVERSIBLE_NOTE


@pytest.mark.parametrize("label", ["Market", "Movie", "Flagship", "Remark", "Archived mail"])
def test_heads_up_words_match_whole_words_only(label: str) -> None:
    assert stage()(act(app=MAIL), ctx(MAIL, e1=TargetInfo("AXButton", label))).outcome is ALLOW


def test_near_is_read_only_when_the_label_is_missing() -> None:
    labelled = TargetInfo("AXButton", "Open", near="Archive")
    assert stage()(act(app=MAIL), ctx(MAIL, e1=labelled)) == StageResult(ALLOW)
    for blank in (None, "", "  "):
        unlabelled = TargetInfo("AXButton", blank, near="Archive")
        assert stage()(act(app=MAIL), ctx(MAIL, e1=unlabelled)) == REVERSIBLE_NOTE


def test_heads_up_only_in_mail_and_productivity_apps() -> None:
    r = stage()(act(app=CALC), ctx(CALC, e1=TargetInfo("AXButton", "Archive")))
    assert r.outcome is ALLOW


def test_live_gate_just_runs_archive_and_rehearsal_says_would_allow() -> None:
    """F187: was a heads-up; now allow with the note, and never a heads-up through the gate."""
    c = ctx(MAIL, e1=TargetInfo("AXButton", "Archive"))
    d = decide(new_gate(), act(app=MAIL), c)
    assert (d.outcome, d.rule_ids) == (ALLOW, ()) and f"note:{REVERSIBLE}" in d.reasons
    c = ctx(MAIL, mode=Mode.REHEARSAL, e1=TargetInfo("AXButton", "Archive"))
    d = decide(new_gate(), act(app=MAIL), c)
    assert (d.outcome, d.would) == (Outcome.REHEARSE, ALLOW)
    assert d.outcome is not HEADS_UP


def test_a_reversible_note_never_lowers_always_confirm() -> None:
    d = decide(new_gate(), act(app=MAIL), ctx(MAIL, e1=TargetInfo("AXButton", "Move to Trash")))
    assert d.outcome is MUST
    assert d.rule_ids[0].startswith("always_confirm.") and REVERSIBLE not in d.rule_ids  # F187: a note only


# --- allow ----------------------------------------------------------------------------------------------


def test_plain_put_in_an_unknown_app_is_allowed() -> None:
    a = act(Verb.PUT, app=CALC, text="hello")
    assert stage()(a, ctx(CALC)) == StageResult(ALLOW)
    assert decide(new_gate(), a, ctx(CALC)).outcome is ALLOW


@pytest.mark.parametrize("verb", sorted(EXEMPT))
def test_exempt_verbs_allow_even_in_terminal(verb: Verb) -> None:
    assert stage()(act(verb, target=None, app=TERMINAL), ctx(TERMINAL)).outcome is ALLOW


def test_exempt_list_is_hard_denys() -> None:
    assert risk.EXEMPT is EXEMPT


# --- high-risk apps -------------------------------------------------------------------------------------


@pytest.mark.parametrize("bundle", [*HIGH_RISK, "COM.APPLE.TERMINAL", "com.apple.terminal.helper",
                                    "Com.Apple.Shortcuts.Extension"])  # fmt: skip
def test_high_risk_apps_must_confirm(bundle: str) -> None:
    app = AppRef(bundle_id=bundle, pid=9, name="X")
    r = stage()(act(app=app, target="e1"), ctx(app, e1=BUTTON))
    assert (r.outcome, r.rule_ids) == (MUST, (HIGH_RISK_APP,))


@pytest.mark.parametrize("bundle", [*PASSWORD_MANAGERS, "com.1password.1password", "COM.BITWARDEN.DESKTOP"])
def test_password_managers_are_no_longer_the_risk_stages(bundle: str) -> None:
    """Policy table (docs/policy.md, human 2026-12-23): password managers deny (hc.safety.policy_stage,
    `deny.password_manager`); the risk stage keeps only their bundle list."""
    from hc.safety.policy_stage import PolicyStage

    app = AppRef(bundle_id=bundle, pid=9, name="X")
    r = stage()(act(app=app, target="e1"), ctx(app, e1=BUTTON))
    assert PASSWORD_MANAGER not in r.rule_ids
    p = PolicyStage()(act(app=app, target="e1"), ctx(app, e1=BUTTON))
    assert (p.outcome, p.rule_ids) == (Outcome.DENY, ("deny.password_manager",))


@pytest.mark.parametrize("bundle", [*PASSWORD_MANAGERS, "com.apple.Terminal"])
def test_password_managers_ask_even_with_every_switch_off(bundle: str) -> None:
    from hc.safety.confirm_rules import Asks

    off = Asks(delete=False, quit=False, high_risk_app=False, select_all_erase=False, unreadable=False)
    app = AppRef(bundle_id=bundle, pid=9, name="X")
    r = RiskStage(risk.default_rules(), asks=off)(act(app=app, target="e1"), ctx(app, e1=BUTTON))
    if bundle in PASSWORD_MANAGERS:  # policy 2026-12-23: PolicyStage's deny, not a risk card
        assert r.outcome is Outcome.ALLOW and PASSWORD_MANAGER not in r.rule_ids
    else:
        assert r.outcome is Outcome.ALLOW and r.reasons == ("note:risk.high_risk_app",)


@pytest.mark.parametrize("verb", [Verb.LOOK, Verb.FIND, Verb.SCROLL])
def test_reading_verbs_in_terminal_still_confirm(verb: Verb) -> None:
    r = stage()(act(verb, target=None, app=TERMINAL), ctx(TERMINAL))
    assert (r.outcome, r.rule_ids) == (MUST, (HIGH_RISK_APP,))
    assert decide(new_gate(), act(verb, target=None, app=TERMINAL), ctx(TERMINAL)).outcome is MUST


def test_dot_boundary() -> None:
    near = AppRef(bundle_id="com.apple.TerminalX", pid=9, name="X")
    assert stage()(act(app=near), ctx(near, e1=BUTTON)).outcome is ALLOW


def _launch(name: str) -> Action:
    return Action(id=ActionId.new(), agent=A, app=TEXTEDIT, verb=Verb.LAUNCH, args={"app": name}, turn=T1)


def test_launching_an_allowed_terminal_confirms() -> None:
    r = stage()(_launch("Terminal"), ctx(TEXTEDIT, TERMINAL))
    assert (r.outcome, r.rule_ids) == (MUST, (HIGH_RISK_APP,))
    d = decide(new_gate(), _launch("Terminal"), ctx(TEXTEDIT, TERMINAL))
    assert (d.outcome, d.rule_ids) == (MUST, (HIGH_RISK_APP,))
    assert stage()(_launch("Calculator"), ctx(TEXTEDIT, CALC)).outcome is ALLOW


# --- unsure ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("verb", [Verb.TAP, Verb.PUT, Verb.PICK])
def test_unresolved_targets_are_unsure(verb: Verb) -> None:
    """F187: a note here; the unreadable fact is one tap through the name floor and always-confirm (H1)."""
    for resolver in (Stub(broken=True), Stub(e1="not a TargetInfo"), Stub()):  # type: ignore[arg-type]
        r = stage()(act(verb, app=CALC, text="x", item="y"), ctx(CALC, resolver=resolver))
        assert r == UNSURE_NOTE
    r = stage()(act(verb, target=None, app=CALC, text="x", item="y"), ctx(CALC))
    assert r == UNSURE_NOTE


def _unknown_verb() -> Any:
    a = act(app=CALC)
    object.__setattr__(a, "verb", "frobnicate")
    return a


def test_unknown_verb_is_unsure_at_the_stage_and_through_the_gate() -> None:
    r = stage()(_unknown_verb(), ctx(CALC, e1=BUTTON))
    assert r == UNSURE_NOTE  # F187: a note at the stage
    d = decide(new_gate(), _unknown_verb(), ctx(CALC, e1=BUTTON))
    assert d.outcome is MUST and "name_floor.unknown" in d.rule_ids  # still one tap through the gate (H1)


# --- soft-fail ------------------------------------------------------------------------------------------


def _raise(*_: object, **__: object) -> Any:
    raise RuntimeError("heuristic blew up")


def test_a_raising_heuristic_soft_fails_to_must(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(risk, "classify", _raise)
    r = stage()(act(app=CALC), ctx(CALC, e1=BUTTON))
    assert (r.outcome, r.rule_ids) == (MUST, (ERROR,))
    r = stage()(act(app=CALC), ctx(CALC, resolver=Stub(broken=True)))
    assert (r.outcome, r.rule_ids) == (MUST, (ERROR,))
    d = decide(new_gate(), act(app=CALC), ctx(CALC, e1=BUTTON))
    assert d.outcome is MUST and ERROR in d.rule_ids and "gate.internal_error" not in d.rule_ids


@pytest.mark.parametrize("exc", [asyncio.CancelledError, KeyboardInterrupt, SystemExit])
def test_cancellation_and_exit_propagate(monkeypatch: pytest.MonkeyPatch, exc: type[BaseException]) -> None:
    def boom(*_: object) -> Any:
        raise exc

    monkeypatch.setattr(risk, "classify", boom)
    with pytest.raises(exc):
        stage()(act(app=CALC), ctx(CALC, e1=BUTTON))


# --- ids and reasons ------------------------------------------------------------------------------------


def test_rule_ids_and_reasons_never_hold_a_floor_word() -> None:
    texts = set(RISK_RULES) | set(risk.REASONS)
    model = {"risk.model_ask", "risk.model_deny"}  # F046
    ids = {REVERSIBLE, SELECT_ALL_ERASE, HIGH_RISK_APP, PASSWORD_MANAGER, UNSURE, ERROR}
    assert ids | model == RISK_RULES
    assert not [t for t in texts for w in FLOOR_WORDS if w in t]


SPOOF = TargetInfo("AXButton", "Archive send_delete pay submit e1 hunter2")


def test_emitted_ids_are_our_own_never_label_or_classifier_text() -> None:
    cases = [
        (act(app=MAIL), ctx(MAIL, e1=SPOOF)),
        (act(app=TERMINAL), ctx(TERMINAL, e1=SPOOF)),
        (act(Verb.PICK, app=MAIL, item="send pay"), ctx(MAIL, e1=SPOOF)),
        (act(app=CALC), ctx(CALC, resolver=Stub(broken=True))),
    ]
    for a, c in cases:
        r = stage()(a, c)
        assert set(r.rule_ids) <= RISK_RULES
        notes = {f"note:{rule}" for rule in RISK_RULES}  # F187: note reasons name our own rule ids
        assert set(r.reasons) <= set(risk.REASONS) | notes


# --- shape: sync, fast, F046 seam -----------------------------------------------------------------------


@pytest.mark.timing
def test_stage_is_sync_and_sub_millisecond() -> None:
    s = stage()
    assert s.name == "risk" and not inspect.iscoroutinefunction(s.__call__)
    c = ctx(MAIL, e1=TargetInfo("AXButton", "Archive"))
    a = act(app=MAIL)
    start = time.perf_counter()
    for _ in range(200):
        s(a, c)
    assert (time.perf_counter() - start) / 200 < 0.001


def test_model_timeout_is_below_the_stage_timeout() -> None:
    assert 0 < MODEL_TIMEOUT_S < STAGE_TIMEOUT_S


class LenientModel:
    """A fake model-backed check (F046) that always says allow."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, action: Any, ctx: Any, heuristic: StageResult) -> StageResult:
        self.calls += 1
        return StageResult(ALLOW)


def test_a_lenient_check_can_never_lower_the_heuristics(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.safety.risk import default_rules

    model = LenientModel()
    s = RiskStage(default_rules(), check=model)
    assert s(act(app=TERMINAL), ctx(TERMINAL, e1=BUTTON)).rule_ids == (HIGH_RISK_APP,)
    c = ctx(TEXTEDIT)
    s(keys("cmd+a"), c)
    r = s(keys("delete"), c)
    assert (r.outcome, r.rule_ids) == (MUST, (SELECT_ALL_ERASE,))
    monkeypatch.setattr(risk, "classify", _raise)
    r = s(act(app=CALC), ctx(CALC, e1=BUTTON))
    assert (r.outcome, r.rule_ids) == (MUST, (ERROR,))
    assert model.calls >= 2


def test_a_check_can_raise_the_outcome_and_a_bad_check_soft_fails() -> None:
    from hc.safety.risk import default_rules

    def strict(action: Any, ctx: Any, heuristic: StageResult) -> StageResult:
        return StageResult(MUST, (UNSURE,), ("risk:unclassified",))

    r = RiskStage(default_rules(), check=strict)(act(Verb.PUT, app=CALC, text="x"), ctx(CALC))
    assert (r.outcome, r.rule_ids) == (MUST, (UNSURE,))
    for bad in (_raise, lambda *a: "allow", lambda *a: StageResult(MUST, ("name_floor.send",))):
        r = RiskStage(default_rules(), check=bad)(act(Verb.PUT, app=CALC, text="x"), ctx(CALC))
        assert (r.outcome, r.rule_ids) == (MUST, (ERROR,))


def test_default_has_no_check() -> None:
    assert stage().check is None


def test_gate_with_risk_is_reused_across_calls() -> None:
    g: Gate = new_gate()
    c = ctx(TEXTEDIT)
    assert decide(g, keys("cmd+a"), c).outcome is ALLOW
    assert decide(g, keys("delete"), c).rule_ids == (SELECT_ALL_ERASE,)
    assert AREA.role == "AXTextArea"
