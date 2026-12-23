"""F192 § 3.1 rows 1, 4, 5, 10 (features.json steps 1, 4, 5, 10): the real Gate on the fake catalog, every
profile, Rehearsal and Live. Exact tiers only; never-allowed apps denied with no card;
high-risk apps just run with a note (ADR 0067);
claims as today. F191's `test_catalog_does_not_widen_gate` is replaced by
`test_catalog_widens_launch_only`."""

import dataclasses

import pytest

from hc.core.action import Action, Verb
from hc.core.catalog import AppCatalog
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import GateContext, Mode, Outcome
from hc.safety.hard_deny import launch_target
from hc.safety.intent import TargetInfo
from unit.safety.gate_support import Stub
from unit.safety.launch_support import (
    CHROME,
    CLI,
    FAKE,
    FIXTURE,
    MODES,
    PROFILES,
    ROWS,
    SAFARI,
    TERMINAL,
    XCODE,
    Entry,
    NoTargets,
    catalog,
    claims,
    ctx,
    decide,
    launch,
    level,
)

BUTTON = TargetInfo("AXButton", "Open")
ALLOWED = {"google chrome": CHROME, "Google Chrome": CHROME, "com.google.Chrome": CHROME, "chrome": CHROME,
           "Safari": SAFARI}  # fmt: skip


@pytest.mark.parametrize("mode", MODES, ids=str)
@pytest.mark.parametrize("profile", sorted(PROFILES))
@pytest.mark.parametrize("name", sorted(ALLOWED))
def test_exact_tiers_allow(name: str, profile: str, mode: Mode) -> None:
    context = ctx(mode=mode, labels=PROFILES[profile])
    action = launch(name)
    assert launch_target(action, context) == (ALLOWED[name], None)  # the exact id, case kept (M3)
    d = decide(action, context)
    if profile == "all-off":  # Reads off (F040): nothing may be touched; a launch is no exception
        assert d.outcome is Outcome.DENY and d.rule_ids == ("label.reads",)
        return
    assert level(d) == "allow", (d.rule_ids, d.reasons)
    assert d.outcome is (Outcome.ALLOW if mode is Mode.LIVE else Outcome.REHEARSE)
    assert not any(r.startswith(("confirm", "risk.high")) for r in d.rule_ids)


@pytest.mark.parametrize("name", ["Chro", "Googl", "hrome", "Chrome Beta x", "Google", "Safar", "com.google"])
def test_no_substring_tier(name: str) -> None:  # M1
    d = decide(launch(name), ctx())
    assert d.outcome is Outcome.DENY and d.rule_ids == ("launch.unknown",)


NEVER = [
    ("System Settings", "deny.system_security"),
    ("com.apple.systempreferences", "deny.system_security"),
    ("com.apple.systempreferences.x", "deny.system_security"),
    ("Passwords", "deny.system_security"),
    ("Keychain Access", "deny.system_security"),
    ("handcuffs", "deny.self"),
    ("dev.handcuffs.client", "deny.self"),
    ("dev.handcuffs.anything", "deny.self"),
    ("self-pid", "deny.self"),
]


@pytest.mark.parametrize("mode", MODES, ids=str)
@pytest.mark.parametrize("profile", sorted(PROFILES))
@pytest.mark.parametrize(("name", "rule"), NEVER, ids=[n for n, _ in NEVER])
def test_never_allowed(name: str, rule: str, profile: str, mode: Mode) -> None:  # M11, M12
    context = ctx(mode=mode, labels=PROFILES[profile])
    if name == "self-pid":  # a catalog entry whose pid is a handcuffs process
        cat = catalog(*ROWS, Entry("com.example.helper", "Helper", (777,)))
        context, name = dataclasses.replace(context, catalog=cat, self_pids=frozenset({777})), "Helper"
    d = decide(launch(name), context)
    assert d.outcome is Outcome.DENY and rule in d.rule_ids
    assert not any(r.startswith(("confirm", "always_confirm", "risk.")) for r in d.rule_ids)


@pytest.mark.parametrize("name", ["System Settings", "Passwords", "Keychain Access"])
def test_never_name_denied_when_absent_from_the_catalog(name: str) -> None:  # M11
    empty = catalog(Entry(FIXTURE.bundle_id, "FixtureApp", (42,)))
    d = decide(launch(name), ctx(empty))
    assert d.outcome is Outcome.DENY and d.rule_ids == ("deny.system_security",)


def test_never_candidate_inside_an_ambiguous_set_denies() -> None:  # M13
    cat = catalog(Entry("com.apple.Passwords", "Vault"), Entry("com.example.vault", "Vault"))
    d = decide(launch("Vault"), ctx(cat))
    assert d.outcome is Outcome.DENY and d.rule_ids == ("deny.system_security",)


HIGH_RISK = {"Terminal": TERMINAL, "terminal": TERMINAL, "iTerm": "com.googlecode.iterm2",
             "Script Editor": "com.apple.ScriptEditor2", "Visual Studio Code": "com.microsoft.VSCode",
             "Xcode": XCODE}  # fmt: skip


@pytest.mark.parametrize("mode", MODES, ids=str)
@pytest.mark.parametrize("profile", sorted(PROFILES))
@pytest.mark.parametrize("name", sorted(HIGH_RISK))
def test_high_risk_launch_just_runs(name: str, profile: str, mode: Mode) -> None:  # M27, M29; ADR 0067
    context = ctx(mode=mode, labels=PROFILES[profile])
    assert launch_target(launch(name), context)[0] == HIGH_RISK[name]  # mixed case kept
    d = decide(launch(name), context)
    assert "risk.high_risk_app" not in d.rule_ids and "note:risk.high_risk_app" in d.reasons
    assert level(d) == ("deny" if profile == "all-off" else "allow")  # all-off: label.reads denies


def test_launch_of_an_app_another_agent_holds() -> None:
    other = AgentRef(id=AgentId("agt_b"), name="Bea")
    d = decide(launch("Google Chrome"), ctx(registry=claims(CLI, (other, CHROME))))
    assert d.outcome is Outcome.DENY and "deny.claim" in d.rule_ids and "claimed-by-other" in d.reasons
    assert "Bea" not in repr(d) and "agt_b" not in " ".join(d.reasons)


def test_catalog_widens_launch_only() -> None:
    """Replaces F191's test_catalog_does_not_widen_gate on purpose (F191 R6 → F192 § 3.3)."""
    assert decide(launch("Google Chrome"), ctx()).outcome is Outcome.ALLOW
    chrome = AppRef(bundle_id=CHROME, pid=501, name="Google Chrome")
    tap = Action(id=ActionId.new(), agent=CLI, app=chrome, verb=Verb.TAP, target="e1", args={},
                 turn=TurnId("trn_t"), line_no=1)  # fmt: skip
    button = dataclasses.replace(ctx(), resolver=Stub(e1=BUTTON))
    d = decide(tap, button)
    assert d.outcome is Outcome.DENY and "deny.not_allowed" in d.rule_ids


def test_without_a_catalog_only_the_allowed_apps_resolve() -> None:
    assert decide(launch("FixtureApp"), ctx(None)).outcome is Outcome.ALLOW
    assert decide(launch("Google Chrome"), ctx(None)).rule_ids == ("launch.unknown",)


@pytest.mark.parametrize("bad", ["catalog", (FIXTURE,), object(), FAKE.apps])
def test_gate_context_catalog_type(bad: object) -> None:  # M28
    with pytest.raises(TypeError):
        GateContext(resolver=NoTargets(), catalog=bad)  # type: ignore[arg-type]
    assert GateContext(resolver=NoTargets(), catalog=FAKE).catalog is FAKE
    assert type(AppCatalog.of_refs((FIXTURE,))) is AppCatalog


# F192 security review LOW: IDEs and terminals that "launch any app" makes reachable tap like the others.
EXTRA_HIGH_RISK = ("com.microsoft.VSCodeInsiders", "com.vscodium", "com.jetbrains.pycharm",
                   "com.jetbrains.intellij", "com.sublimetext.4", "com.exafunction.windsurf", "co.zeit.hyper",
                   "org.tabby")  # fmt: skip


@pytest.mark.parametrize("bundle", EXTRA_HIGH_RISK)
def test_more_ides_and_terminals_are_high_risk(bundle: str) -> None:
    from hc.safety.risk import _under, default_rules

    assert _under(bundle.casefold(), default_rules().high_risk), bundle


CURSOR = AppRef(bundle_id="com.todesktop.230313mzl4w4u92", pid=77, name="Cursor")  # a high-risk code editor


def _from_cursor(mode: Mode = Mode.LIVE) -> GateContext:
    registry = claims()
    registry.claim(CLI, CURSOR)
    return dataclasses.replace(ctx(mode=mode, registry=registry), allowed_apps=(CURSOR,))


@pytest.mark.parametrize("mode", MODES, ids=str)
def test_launching_from_a_high_risk_app_just_runs(mode: Mode) -> None:
    """Human 2026-12-22: a launch doesn't touch the app the task is in, so starting in a code editor
    (Cursor) doesn't make "open Chrome" ask; only the launched app's own risk counts."""
    d = decide(launch("Google Chrome", app=CURSOR), _from_cursor(mode))
    assert level(d) == "allow", (d.rule_ids, d.reasons)
    assert "risk.high_risk_app" not in d.rule_ids


def test_launching_a_high_risk_app_from_a_high_risk_app_just_runs() -> None:  # ADR 0067
    d = decide(launch("Terminal", app=CURSOR), _from_cursor())
    assert level(d) == "allow" and "note:risk.high_risk_app" in d.reasons


def test_other_actions_in_a_high_risk_app_just_run() -> None:  # ADR 0067
    tap = Action(id=ActionId.new(), agent=CLI, app=CURSOR, verb=Verb.TAP, target="e1", args={},
                 turn=TurnId("trn_t"), line_no=1)  # fmt: skip
    d = decide(tap, dataclasses.replace(_from_cursor(), resolver=Stub(e1=BUTTON)))
    assert "risk.high_risk_app" not in d.rule_ids and "note:risk.high_risk_app" in d.reasons


PASSWORD_MANAGERS = (Entry("com.1password.1password", "1Password"),
                     Entry("com.agilebits.onepassword7", "1Password 7"),
                     Entry("com.bitwarden.desktop", "Bitwarden"))  # fmt: skip


@pytest.mark.parametrize("entry", PASSWORD_MANAGERS, ids=lambda e: e.name)
def test_password_managers_tap_on_launch_and_inside(entry: Entry) -> None:
    """Security pass 2026-12-22 HIGH: launch any app made password managers reachable with no tap."""
    context = ctx(catalog(*ROWS, entry))
    d = decide(launch(entry.name), context)
    # policy 2026-12-23 (docs/policy.md): a password manager is denied, on launch and inside
    assert level(d) == "deny" and "policy:password_manager" in d.reasons
    assert "deny.password_manager" in d.rule_ids
    app = AppRef(bundle_id=entry.bundle_id, pid=88, name=entry.name)
    registry = claims()
    registry.claim(CLI, app)
    inside = dataclasses.replace(context, allowed_apps=(app,), claims=registry, resolver=Stub(e1=BUTTON))
    tap = Action(id=ActionId.new(), agent=CLI, app=app, verb=Verb.TAP, target="e1", args={},
                 turn=TurnId("trn_t"), line_no=1)  # fmt: skip
    assert "deny.password_manager" in decide(tap, inside).rule_ids
