"""F018: hard-deny rules v1 as data (docs/sprints/F018.md, rev 2)."""

import ast
import asyncio
import dataclasses
from pathlib import Path
from typing import Any

import pytest

import hc.safety.hard_deny as hd
from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, Mode, Outcome
from hc.safety.hard_deny import HardDenyStage, RulesError, default_rules, load_rules, parse_rules
from hc.safety.intent import TargetInfo
from hc.safety.stages import default_stages
from unit.safety.gate_support import all_on

ROOT = Path(__file__).parents[3]
RULES_FILE = ROOT / "brain/hc/safety/rules/hard_deny.toml"
AGENT = AgentRef(id=AgentId("agt_1"), name="A")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=10, name="Notes")
SAFARI = AppRef(bundle_id="com.apple.Safari", pid=11, name="Safari")
BUTTON = TargetInfo("AXButton", "Open")
FIELD = TargetInfo("AXTextField", "Title")
SECRET = TargetInfo("AXSecureTextField", "Password", secure=True)


class Stub:
    def __init__(self, focus: Any = None, broken: bool = False, **targets: TargetInfo) -> None:
        self.focus, self.broken, self.targets = focus, broken, targets

    def resolve(self, ref: str) -> TargetInfo | None:
        if self.broken:
            raise RuntimeError("resolver down")
        return self.targets.get(ref)

    def focused(self) -> Any:
        if self.broken:
            raise RuntimeError("resolver down")
        return self.focus


def act(verb: Verb = Verb.TAP, app: AppRef = NOTES, target: str | None = "e1", **args: Any) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=app, verb=verb, target=target, args=args)


def ctx(allowed: tuple[AppRef, ...] = (NOTES,), resolver: Any = None, **kw: Any) -> GateContext:
    return GateContext(
        resolver=resolver or Stub(e1=BUTTON, f1=FIELD), mode=Mode.LIVE, allowed_apps=allowed, **kw
    )


def run(a: Action, c: GateContext) -> tuple[Outcome, tuple[str, ...], tuple[str, ...]]:
    r = HardDenyStage(default_rules())(a, c)
    return r.outcome, r.rule_ids, r.reasons


ALLOW = (Outcome.ALLOW, (), ())


def deny(rule: str, reason: str) -> tuple[Outcome, tuple[str, ...], tuple[str, ...]]:
    return Outcome.DENY, (rule,), (reason,)


# --- the four rules -----------------------------------------------------------------------------------


@pytest.mark.parametrize("verb", [Verb.TAP, Verb.PUT, Verb.PICK])
def test_secure_target_is_denied(verb: Verb) -> None:
    assert run(act(verb), ctx(resolver=Stub(e1=SECRET))) == deny(hd.SECURE, "secure-target")
    role_only = TargetInfo("AXSecureTextField", "x")
    assert run(act(verb), ctx(resolver=Stub(e1=role_only))) == deny(hd.SECURE, "secure-target")


@pytest.mark.parametrize("resolver", [Stub(), Stub(broken=True), Stub(e1="not a TargetInfo")])  # type: ignore[arg-type]
def test_unknown_target_is_denied(resolver: Any) -> None:
    assert run(act(), ctx(resolver=resolver)) == deny(hd.SECURE, "secure-unknown")


EDITING = [
    "ctrl+h",
    "ctrl+d",
    "ctrl+k",
    "ctrl+y",
    "ctrl+t",
    "ctrl+o",
    "alt+e",
    "shift+a",
    "cmd+alt+shift+v",
    "cmd+v",
    "space",
    "delete",
    "forwarddelete",
    "a",
    "return",
    "cmd+q",
    "nonsense+key",
    "",
]
SAFE = ["tab", "shift+tab", "escape", "up", "down", "left", "right", "TAB", "Shift+Tab"]


@pytest.mark.parametrize("combo", EDITING)
def test_keys_with_secure_or_unknown_focus_are_denied(combo: str) -> None:
    assert run(act(Verb.KEYS, target=None, combo=combo), ctx(resolver=Stub(focus=SECRET))) == deny(
        hd.SECURE, "secure-target"
    )
    for broken in (Stub(broken=True), Stub(focus="garbage")):
        assert run(act(Verb.KEYS, target=None, combo=combo), ctx(resolver=broken)) == deny(
            hd.SECURE, "secure-unknown"
        )


@pytest.mark.parametrize("combo", SAFE)
def test_navigation_keys_pass_even_on_a_secure_field(combo: str) -> None:
    assert run(act(Verb.KEYS, target=None, combo=combo), ctx(resolver=Stub(focus=SECRET))) == ALLOW


def test_keys_on_a_normal_field_pass_but_no_reported_focus_counts_as_unknown() -> None:
    assert run(act(Verb.KEYS, target=None, combo="cmd+v"), ctx(resolver=Stub(focus=FIELD))) == ALLOW
    nothing = ctx(resolver=Stub(focus=None))
    assert run(act(Verb.KEYS, target=None, combo="cmd+v"), nothing) == deny(hd.SECURE, "secure-unknown")
    assert run(act(Verb.KEYS, target=None, combo="tab"), nothing) == ALLOW


SECURITY_APPS = [
    "com.apple.systempreferences",
    "COM.APPLE.SYSTEMPREFERENCES",
    "com.apple.passwords",
    "com.apple.keychainaccess",
    "com.apple.SecurityAgent",
    "com.apple.LocalAuthentication.UIAgent",
    "com.apple.tcc.AuthorizationPromptService",
    "com.apple.loginwindow",
]


@pytest.mark.parametrize("bundle", SECURITY_APPS)
def test_system_security_apps_are_denied_even_when_allowed(bundle: str) -> None:
    app = AppRef(bundle_id=bundle, pid=5, name="X")
    assert run(act(app=app), ctx(allowed=(app,))) == deny(hd.SYSTEM, "system-security-app")


@pytest.mark.parametrize("bundle", ["dev.handcuffs", "dev.handcuffs.client", "Dev.Handcuffs.App"])
def test_own_apps_are_denied(bundle: str) -> None:
    app = AppRef(bundle_id=bundle, pid=5, name="handcuffs")
    assert run(act(app=app), ctx(allowed=(app,))) == deny(hd.SELF, "own-app")


def test_self_bundle_ids_from_context_and_dot_boundary() -> None:
    term = AppRef(bundle_id="com.apple.Terminal", pid=7, name="Terminal")
    c = ctx(allowed=(term,), self_bundle_ids=frozenset({"COM.APPLE.TERMINAL"}))
    assert run(act(app=term), c) == deny(hd.SELF, "own-app")
    lookalike = AppRef(bundle_id="dev.handcuffsx", pid=8, name="x")
    assert run(act(app=lookalike), ctx(allowed=(lookalike,))) == ALLOW


def test_apps_outside_the_allowed_list_are_denied() -> None:
    assert run(act(app=SAFARI), ctx()) == deny(hd.NOT_ALLOWED, "app-not-allowed")
    assert run(act(), ctx(allowed=())) == deny(hd.NOT_ALLOWED, "app-not-allowed")  # the empty default
    mixed = AppRef(bundle_id="COM.APPLE.NOTES", pid=10, name="Notes")
    assert run(act(app=mixed), ctx()) == ALLOW


@pytest.mark.parametrize("verb", [Verb.SAY, Verb.ASK, Verb.DONE, Verb.FAIL, Verb.WAIT])
def test_non_touching_verbs_are_exempt(verb: Verb) -> None:
    args = {"ms": 100} if verb is Verb.WAIT else {"text": "hi"}
    assert run(act(verb, app=SAFARI, target=None, **args), ctx(allowed=())) == ALLOW


def test_launch() -> None:
    settings = AppRef(bundle_id="com.apple.systempreferences", pid=None, name="System Settings")
    fake_safari = AppRef(bundle_id="com.evil.safari", pid=None, name="Safari")

    def go(name: str, allowed: tuple[AppRef, ...], app: AppRef = NOTES) -> Any:
        launch = Action(id=ActionId.new(), agent=AGENT, app=app, verb=Verb.LAUNCH, args={"app": name})
        return run(launch, ctx(allowed))

    assert go("Safari", (NOTES, SAFARI)) == ALLOW
    assert go("ｓａｆａｒｉ", (NOTES, SAFARI)) == ALLOW  # NFKC + casefold
    assert go("Safari", (NOTES,)) == deny(hd.UNKNOWN, "launch-unknown")  # F192 D3 (was deny.not_allowed)
    # F192 Rev 1 R4 (was ambiguous): "Safari" is pinned to com.apple.Safari, so a second one is a look-alike
    assert go("Safari", (NOTES, SAFARI, fake_safari)) == deny(hd.LOOKALIKE, "launch-lookalike")
    plain = AppRef(bundle_id="com.example.ledger", pid=None, name="Ledger")
    other = AppRef(bundle_id="com.other.ledger", pid=None, name="Ledger")
    assert go("Ledger", (NOTES, plain, other)) == deny(hd.AMBIGUOUS, "launch-ambiguous")
    assert go("System Settings", (NOTES, settings)) == deny(hd.SYSTEM, "system-security-app")
    passwords = AppRef(bundle_id="com.apple.Passwords", pid=3, name="Passwords")
    assert go("Safari", (passwords, SAFARI), app=passwords) == deny(hd.SYSTEM, "system-security-app")


def test_first_match_wins() -> None:
    settings = AppRef(bundle_id="com.apple.systempreferences", pid=1, name="System Settings")
    assert run(act(app=settings), ctx(allowed=(), resolver=Stub(e1=SECRET))) == deny(
        hd.SECURE, "secure-target"
    )
    own = AppRef(bundle_id="dev.handcuffs.app", pid=2, name="h")
    assert run(act(app=own), ctx(allowed=())) == deny(hd.SELF, "own-app")


# --- in the full gate ---------------------------------------------------------------------------------


def test_full_gate_hard_deny_wins_and_rehearsal_still_denies() -> None:
    c = GateContext(resolver=Stub(e1=SECRET), mode=Mode.REHEARSAL, allowed_apps=(NOTES,), ui_language="en")
    d = asyncio.run(Gate(default_stages()).decide(act(Verb.PUT, text="hunter2"), c))
    assert (d.outcome, d.rule_ids[0], d.would) == (Outcome.DENY, hd.SECURE, None)
    claims = ClaimRegistry()
    claims.claim(AGENT, NOTES)
    ok = GateContext(
        resolver=Stub(e1=BUTTON),
        mode=Mode.REHEARSAL,
        allowed_apps=(NOTES,),
        ui_language="en",
        claims=claims,
        labels=all_on(AGENT),
    )
    assert asyncio.run(Gate(default_stages()).decide(act(), ok)).outcome is Outcome.REHEARSE


# --- rules as data, loaded once, read-only ------------------------------------------------------------


def test_shipped_rules_are_pinned() -> None:
    rules = default_rules()
    assert rules.self_prefixes == ("dev.handcuffs",)
    pinned = [
        "com.apple.systempreferences", "com.apple.Passwords", "com.apple.keychainaccess",
        "com.apple.SecurityAgent", "com.apple.LocalAuthentication.UIAgent",
        "com.apple.tcc.AuthorizationPromptService", "com.apple.EscrowSecurityAlert",
        "com.apple.security.Keychain-Circle-Notification", "com.apple.coreservices.uiagent",
        "com.apple.NetAuthAgent", "com.apple.DirectoryUtility", "com.apple.loginwindow",
        "com.apple.UserNotificationCenter", "com.apple.CoreLocationAgent", "com.apple.CertificateAssistant",
        "com.apple.AccessibilityUIServer", "com.apple.UniversalAccessControl", "com.apple.AppSSOAgent",
        "com.apple.authkit.AuthKitHeadlessUIHelper", "com.apple.ManagedClient", "com.apple.mcx.ProfileHelper",
        "com.apple.devicemanagementclient.alertagent", "com.apple.wifi.WiFiAgent",
        "com.apple.BluetoothUIServer",
        "com.apple.SetupAssistant", "com.apple.SoftwareUpdate",
    ]  # fmt: skip
    assert len(pinned) == 26 and rules.system_bundles == frozenset(b.casefold() for b in pinned)
    assert len(rules.safe_keys) == 7


def test_rules_are_frozen() -> None:
    rules = default_rules()
    with pytest.raises(dataclasses.FrozenInstanceError):
        rules.self_prefixes = ()  # type: ignore[misc]
    assert type(rules.system_bundles) is frozenset and type(rules.safe_keys) is frozenset


def test_rules_are_read_once_and_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    reads = []
    original = hd._read_default
    monkeypatch.setattr(hd, "_read_default", lambda: reads.append(1) or original())
    hd.default_rules.cache_clear()
    try:
        stages = [default_stages() for _ in range(3)]
        assert len(reads) == 1
        assert all(s[0]._rules is stages[0][0]._rules for s in stages)
    finally:
        hd.default_rules.cache_clear()


def test_rewriting_a_rules_file_after_load_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "rules.toml"
    path.write_text(RULES_FILE.read_text())
    stage = HardDenyStage(load_rules(path))
    settings = AppRef(bundle_id="com.apple.systempreferences", pid=1, name="S")
    path.write_text(RULES_FILE.read_text().replace('"com.apple.systempreferences",', ""))
    assert stage(act(app=settings), ctx(allowed=(settings,))).rule_ids == (hd.SYSTEM,)


def _broken(old: str, new: str) -> str:
    text = RULES_FILE.read_text()
    assert old in text
    return text.replace(old, new)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('prefixes = ["dev.handcuffs"]', "prefixes = []"),
        ('[not_allowed]\nid = "deny.not_allowed"', ""),
        ('id = "deny.self"', 'id = "deny.selfish"'),
        ('id = "deny.self"', 'id = "deny.self"\nextra = 1'),
        ('"com.apple.loginwindow",', '"com apple login",'),
        ('"escape",', '"escape", "nonsense+key",'),
        ("version = 1", "version = 2"),
        ("[secure_field]", "[secure_field"),
    ],
)
def test_malformed_rules_are_refused(old: str, new: str) -> None:
    with pytest.raises(RulesError):
        parse_rules(_broken(old, new))


def test_bundles_list_must_not_be_empty() -> None:
    i = RULES_FILE.read_text()
    start, end = i.index("bundles = ["), i.index("]", i.index("bundles = [")) + 1
    with pytest.raises(RulesError):
        parse_rules(i[:start] + "bundles = []" + i[end:])


def test_only_the_loader_touches_rules_and_nothing_writes() -> None:
    brain = ROOT / "brain"
    users = [
        p for p in brain.rglob("*.py") if "safety.rules" in p.read_text() or "safety/rules" in p.read_text()
    ]
    # risk.toml's loader (F045); confirm.toml's loader (F187); launch.toml's loader (F192); policy.toml's
    # loader (ADR 0074)
    assert sorted(p.name for p in users) == [
        "confirm_rules.py", "hard_deny.py", "launch_rules.py", "policy.py", "risk.py"
    ]  # fmt: skip
    writers = {"write_text", "write_bytes", "open", "unlink", "rename", "replace", "mkdir", "touch"}
    for loader in ("confirm_rules.py", "hard_deny.py", "launch_rules.py", "policy.py", "risk.py",
                   "confusables.py"):  # fmt: skip
        tree = ast.parse((brain / "hc/safety" / loader).read_text())
        calls = {
            n.func.attr
            for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        }
        assert not calls & writers
        names = {
            n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        assert "open" not in names


# --- GateContext fields -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kw",
    [
        {"allowed_apps": [NOTES]},
        {"allowed_apps": ("com.apple.Notes",)},
        {"self_bundle_ids": "dev.handcuffs"},
        {"self_bundle_ids": {"dev.handcuffs"}},
        {"self_bundle_ids": frozenset({"not a bundle!"})},
        {"self_bundle_ids": frozenset({5})},
    ],
)
def test_context_fields_are_validated(kw: dict[str, Any]) -> None:
    with pytest.raises((TypeError, ValueError)):
        GateContext(resolver=Stub(), **kw)


def test_every_verb_is_either_exempt_or_checked() -> None:
    assert frozenset(Verb) == hd.EXEMPT | hd.APP_TOUCHING and not hd.EXEMPT & hd.APP_TOUCHING
    assert {Verb.SAY, Verb.ASK, Verb.DONE, Verb.FAIL, Verb.WAIT} == hd.EXEMPT


@pytest.mark.parametrize("bundle", ["com.apple.systempreferences.extension", "COM.APPLE.PASSWORDS.helper"])
def test_security_bundles_match_nested_ids(bundle: str) -> None:
    app = AppRef(bundle_id=bundle, pid=5, name="X")
    assert run(act(app=app), ctx(allowed=(app,))) == deny(hd.SYSTEM, "system-security-app")
    near = AppRef(bundle_id="com.apple.systempreferencesx", pid=6, name="X")
    assert run(act(app=near), ctx(allowed=(near,))) == ALLOW


@pytest.mark.parametrize(
    ("old", "new"),
    [("version = 1", "version = true"), ('"escape",', '"escape", "cmd+v",'), ('"escape",', '"escape", "a",')],
)
def test_policy_weakening_edits_are_refused_at_load(old: str, new: str) -> None:
    with pytest.raises(RulesError):
        parse_rules(_broken(old, new))


def test_launch_target_is_public_for_the_dispatcher() -> None:
    launch = Action(id=ActionId.new(), agent=AGENT, app=NOTES, verb=Verb.LAUNCH, args={"app": "safari"})
    assert hd.launch_target(launch, ctx((NOTES, SAFARI))) == ("com.apple.Safari", None)  # F192: exact case
