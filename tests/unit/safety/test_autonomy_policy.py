"""Autonomy policy (human 2026-12-22, ADR 0067): only sending and spending ask, plus the security floor
(macOS permission grants, password managers). Delete, quit, high-risk apps (terminals, IDEs, editors,
Installer, Script Editor, Automator, Shortcuts), select-all-erase, unplaced keys and unreadable controls in a
normal window just run with a `note:<rule id>`. Hard denies are unchanged. Each relaxed class comes back with
one switch in `rules/confirm.toml` `[asks]`.
"""

import asyncio
import dataclasses
from collections.abc import Callable
from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.refs import AppRef
from hc.safety.confirm_rules import Asks, default_rules, parse_rules
from hc.safety.gate import Gate, GateDecision, Outcome
from hc.safety.hard_deny import RulesError
from hc.safety.risk import MIN_PASSWORD_MANAGERS
from hc.safety.risk import default_rules as risk_rules
from hc.safety.stages import default_stages
from unit.safety.launch_support import ROWS, Entry, catalog, claims, ctx, launch, level
from unit.safety.smooth_support import (
    CHROME,
    FINDER,
    NOTES,
    TERMINAL,
    TEXTEDIT,
    View,
    act,
    area,
    button,
    field,
    judge,
    keys,
    notes,
    put,
    tap,
)

DELETE, QUIT = "always_confirm.delete", "always_confirm.quit"
SEND, SPEND, GRANT = "always_confirm.send", "always_confirm.spend", "always_confirm.grant"
HIGH, ERASE, UNKNOWN = "risk.high_risk_app", "risk.select_all_erase", "name_floor.unknown"
OVERSIZED, LONG = "name_floor.oversized", "x" * 5000
LIST = button("Files", role="AXList")
ALL_ASKS = Asks(delete=True, quit=True, high_risk_app=True, select_all_erase=True, unreadable=True)
DENY_PM = "deny.password_manager"  # policy 2026-12-23 (docs/policy.md)
ONE_PASSWORD, ITERM = "com.1password.1password", "com.googlecode.iterm2"

JUST_RUNS: dict[str, tuple[Callable[..., GateDecision], str]] = {
    "delete": (lambda **k: tap(button("Delete"), **k), DELETE),
    "move to trash": (lambda **k: tap(button("Move to Trash"), **k), DELETE),
    "don't save": (lambda **k: tap(button("Don't Save"), **k), DELETE),
    "empty trash": (lambda **k: tap(button("Empty Trash"), **k), DELETE),
    "cmd+backspace in finder": (lambda **k: keys("cmd+backspace", LIST, FINDER, **k),
                                DELETE),
    "unplaced key": (lambda **k: keys("cmd+shift+k", button("Details"), **k), DELETE),
    "cmd+q": (lambda **k: keys("cmd+q", button("Details"), **k), QUIT),
    "put in terminal": (lambda **k: put(area("Shell"), "ls", TERMINAL, **k), HIGH),
    "tap in xcode": (lambda **k: tap(button("Details"), "com.apple.dt.Xcode", **k), HIGH),
    "tap in script editor": (lambda **k: tap(button("Details"), "com.apple.ScriptEditor2", **k), HIGH),
    "tap in installer": (lambda **k: tap(button("Details"), "com.apple.installer", **k), HIGH),
    "tap in shortcuts": (lambda **k: tap(button("Details"), "com.apple.shortcuts", **k), HIGH),
    "tap in automator": (lambda **k: tap(button("Details"), "com.apple.Automator", **k), HIGH),
    "tap into a long note": (lambda **k: tap(area("Body", value=LONG), NOTES, **k), OVERSIZED),
}  # fmt: skip


def _asks_on() -> list[Any]:
    return default_stages(dataclasses.replace(default_rules(), asks=ALL_ASKS))


@pytest.mark.parametrize("row", sorted(JUST_RUNS))
def test_relaxed_class_just_runs_with_a_note(row: str) -> None:
    run, rule = JUST_RUNS[row]
    d = run()
    assert d.outcome is Outcome.ALLOW, (row, d.outcome, d.rule_ids, d.reasons)
    assert f"note:{rule}" in notes(d), (row, d.reasons)


@pytest.mark.parametrize("row", sorted(JUST_RUNS))
def test_one_switch_turns_each_class_back_on(row: str) -> None:
    run, rule = JUST_RUNS[row]
    d = run(stages=_asks_on())
    assert d.outcome is Outcome.CONFIRM_MUST and rule in d.rule_ids, (row, d.rule_ids)


def test_select_all_then_put_just_runs_and_switches_back_on() -> None:
    for stages, want in ((default_stages(), Outcome.ALLOW), (_asks_on(), Outcome.CONFIRM_MUST)):
        view = View(area("Body"), e1=area("Body"))
        judge(act(Verb.KEYS, None, bundle=TEXTEDIT, combo="cmd+a"), view, stages=stages)
        d = judge(act(Verb.PUT, bundle=TEXTEDIT, text="x"), view, stages=stages)
        assert d.outcome is want, (d.rule_ids, d.reasons)
        assert ERASE in d.rule_ids or f"note:{ERASE}" in notes(d)


STILL_ASKS: dict[str, tuple[Callable[[], GateDecision], str]] = {
    "tap send": (lambda: tap(button("Send")), "name_floor.send"),
    "return in a message field": (lambda: keys("return", field("Message")), SEND),
    "buy now": (lambda: tap(button("Buy now")), SPEND),
    "pay $5": (lambda: tap(button("Pay $5")), "name_floor.pay"),
    "allow": (lambda: tap(button("Allow")), GRANT),
    "install": (lambda: tap(button("Install")), GRANT),
    "long note with a dialog up": (lambda: judge(act(Verb.TAP), View(modal=True, e1=area(value=LONG))),
                                   OVERSIZED),
    "long note in a sheet": (lambda: tap(area("Body", value=LONG, context="sheet")), OVERSIZED),
    "long note named send": (lambda: tap(area("Send", value=LONG)), "name_floor.send"),
    "long note with bidi": (lambda: tap(area("Body", value=LONG + "\u202e")), OVERSIZED),
    "long-label link": (lambda: tap(button("y" * 5000, role="AXLink")), OVERSIZED),
    "long button value": (lambda: tap(button("Details", value=LONG)), OVERSIZED),
    "return with focus in a sheet": (lambda: keys("return", button("Details", context="sheet")), UNKNOWN),
    "return on a plain button": (lambda: keys("return", button("Go", window_default_button=False)), SEND),
    "bidi label": (lambda: tap(button("‮dneS")), UNKNOWN),
    "oversized label": (lambda: tap(button("x" * 5000)), OVERSIZED),
    # security pass 2026-12-22 LOW: a web text box or a combo box can hide a price past the cap
    "long web field": (lambda: tap(field("Details", value=LONG, in_web=True), CHROME), OVERSIZED),
    "long field, in_web unknown": (lambda: tap(field("Details", value=LONG, in_web=None)), OVERSIZED),
    "long combo box": (lambda: tap(field("Amount", role="AXComboBox", value=LONG)), OVERSIZED),
    # security pass 2026-12-22 HIGH/MEDIUM: Return-equivalents and typed control characters run a command
    "ctrl+m in iterm": (lambda: keys("ctrl+m", area("Shell"), ITERM), SEND),
    "ctrl+j in terminal": (lambda: keys("ctrl+j", area("Shell"), TERMINAL), SEND),
    "ctrl+o in terminal": (lambda: keys("ctrl+o", area("Shell"), TERMINAL), SEND),
    "ctrl+shift+m in iterm": (lambda: keys("control+shift+M", area("Shell"), ITERM), SEND),
    "ctrl+m in a chat field": (lambda: keys("ctrl+m", field("Message")), SEND),
    "put with ^O into iterm": (lambda: put(area("Shell"), "ls\x0f", ITERM), SEND),
    "put with ESC into terminal": (lambda: put(area("Shell"), "ls\x1b[A", TERMINAL), SEND),
    "put with DEL into notes": (lambda: put(area("Body"), "a\x7fb", NOTES), SEND),
    "put with NUL": (lambda: put(field("Title"), "a\x00b"), SEND),
}  # fmt: skip
# The policy table (docs/policy.md, human 2026-12-23): password managers and permission prompts deny.
NOW_DENIES: dict[str, tuple[Callable[[], GateDecision], str]] = {
    "ok in a sheet": (lambda: tap(button("OK", context="sheet")), "deny.permission_prompt"),
    "delete in a password manager": (lambda: tap(button("Delete"), ONE_PASSWORD), DENY_PM),
}


@pytest.mark.parametrize("row", sorted(NOW_DENIES))
def test_permission_prompts_and_password_managers_now_deny(row: str) -> None:
    run, rule = NOW_DENIES[row]
    d = run()
    assert d.outcome is Outcome.DENY and rule in d.rule_ids, (row, d.outcome, d.rule_ids)


@pytest.mark.parametrize("row", sorted(STILL_ASKS))
def test_send_spend_grant_and_the_floors_still_ask(row: str) -> None:
    run, rule = STILL_ASKS[row]
    d = run()
    assert d.outcome is Outcome.CONFIRM_MUST, (row, d.outcome, d.rule_ids, d.reasons)
    assert rule in d.rule_ids, (row, d.rule_ids)


PASSWORD_MANAGERS = ("com.1password.1password", "com.agilebits.onepassword7", "com.bitwarden.desktop",
                     "com.dashlane.dashlanephonefinal", "org.keepassxc.keepassxc", "com.lastpass.LastPass",
                     "me.proton.pass.electron", "in.sinew.Enpass-Desktop")  # fmt: skip


@pytest.mark.parametrize("bundle", PASSWORD_MANAGERS)
@pytest.mark.parametrize("verb", ["tap", "put", "keys"])
def test_password_managers_deny_inside(bundle: str, verb: str) -> None:
    if verb == "tap":
        d = tap(button("Details"), bundle)
    elif verb == "put":
        d = put(field("Search"), "x", bundle)
    else:
        d = keys("cmd+f", button("Details"), bundle)
    assert d.outcome is Outcome.DENY and DENY_PM in d.rule_ids, (
        bundle,
        verb,
        d.rule_ids,
    )  # policy 2026-12-23


@pytest.mark.parametrize(
    "entry",
    [Entry("com.1password.1password", "1Password"), Entry("com.bitwarden.desktop", "Bitwarden")],
    ids=lambda e: e.name,
)
def test_password_managers_deny_on_launch(entry: Entry) -> None:
    d = asyncio.run(Gate(default_stages()).decide(launch(entry.name), ctx(catalog(*ROWS, entry))))
    assert level(d) == "deny" and DENY_PM in d.rule_ids  # policy 2026-12-23
    assert "policy:password_manager" in d.reasons


@pytest.mark.parametrize("name", ["Terminal", "Xcode", "Script Editor", "Visual Studio Code", "iTerm"])
def test_launching_a_terminal_or_ide_just_runs(name: str) -> None:
    d = asyncio.run(Gate(default_stages()).decide(launch(name), ctx()))
    assert level(d) == "allow", (d.rule_ids, d.reasons)
    assert f"note:{HIGH}" in d.reasons


def test_password_managers_are_not_on_the_relaxable_list() -> None:
    rules = risk_rules()
    assert rules.password_managers >= MIN_PASSWORD_MANAGERS
    assert rules.password_managers.isdisjoint(rules.high_risk)


@pytest.mark.parametrize("bad", ["send", "spend", "grant", "password_manager", "credential", "secure_field"])
def test_asks_table_cannot_switch_off_the_floor(bad: str) -> None:
    text = _confirm_text() + _ASKS.replace("[asks]\n", f"[asks]\n{bad} = false\n")
    with pytest.raises(RulesError):
        parse_rules(text)


def test_asks_table_needs_bools() -> None:
    with pytest.raises(RulesError):
        parse_rules(_confirm_text() + _ASKS.replace("delete = false", 'delete = "no"'))


def test_a_rules_file_without_asks_asks_for_everything() -> None:
    assert parse_rules(_confirm_text()).asks == ALL_ASKS  # the shipped file has none: the table decides


def test_the_shipped_file_may_not_hold_asks_or_a_send_tap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Policy table (2026-12-23): the switches are its cells; a copy with [asks] is refused at load."""
    import importlib.resources

    from hc.safety import confirm_rules

    real = importlib.resources.files

    class Files:
        def __init__(self, pkg: str) -> None:
            self.pkg = pkg

        def joinpath(self, name: str) -> Any:
            got = real(self.pkg).joinpath(name)
            return type("F", (), {"read_text": lambda _s, encoding: got.read_text(encoding) + _ASKS})()

    monkeypatch.setattr(confirm_rules.importlib.resources, "files", Files)
    confirm_rules.default_rules.cache_clear()
    try:
        with pytest.raises(RulesError):
            confirm_rules.default_rules()
    finally:
        monkeypatch.undo()
        confirm_rules.default_rules.cache_clear()


def test_the_shipped_asks_are_the_human_policy() -> None:
    assert default_rules().asks == Asks(delete=False, quit=False, high_risk_app=False, select_all_erase=False,
                                        unreadable=False)  # fmt: skip
    assert default_rules().send_taps is True


def test_secure_fields_and_never_apps_still_deny() -> None:
    secret = put(_secure(), "hunter2")
    assert secret.outcome is Outcome.DENY
    settings = tap(button("Details"), "com.apple.systempreferences")
    assert settings.outcome is Outcome.DENY and "deny.system_security" in settings.rule_ids
    passwords = tap(button("Details"), "com.apple.Passwords")
    assert passwords.outcome is Outcome.DENY


def test_unresolved_or_unreadable_targets_still_deny() -> None:
    for view in (View(), View(modal=True), View(error=True)):
        assert judge(act(Verb.TAP), view).outcome is Outcome.DENY


def test_never_launch_still_denies() -> None:
    for name in ("System Settings", "Passwords", "Keychain Access", "handcuffs"):
        d = asyncio.run(Gate(default_stages()).decide(launch(name), ctx()))
        assert d.outcome is Outcome.DENY, (name, d.rule_ids)


def test_high_risk_app_claims_still_apply() -> None:
    term = AppRef(bundle_id=TERMINAL, pid=99, name="Terminal")
    registry = claims()
    context = dataclasses.replace(ctx(), allowed_apps=(term,), claims=registry)
    tap_act = dataclasses.replace(act(Verb.TAP, bundle=TERMINAL), agent=launch("x").agent, app=term)
    d = asyncio.run(
        Gate(default_stages()).decide(
            tap_act, dataclasses.replace(context, resolver=View(e1=button("Details")))
        )
    )
    assert d.outcome is Outcome.DENY  # not claimed: scope denies, autonomy doesn't widen claims


def _secure() -> Any:
    return field("Password", role="AXSecureTextField", secure=True)


_ASKS = (
    "\n[asks]\ndelete = false\nquit = false\nhigh_risk_app = false\nselect_all_erase = false\n"
    "unreadable = false\n"
)


def _confirm_text() -> str:
    import importlib.resources

    return importlib.resources.files("hc.safety.rules").joinpath("confirm.toml").read_text(encoding="utf-8")


CURSOR = "com.todesktop.230313mzl4w4u92"


@pytest.mark.parametrize("verb", [Verb.BRING_FORWARD, Verb.LOOK, Verb.FIND, Verb.SCROLL])
def test_bring_forward_and_reads_in_cursor_just_run_live(verb: Verb) -> None:
    """Live case 2026-12-22 (main ce194576): a task that started in Cursor got a "bring forward · high-risk
    app" card. Every verb in a high-risk app just runs now; only password managers ask."""
    args = {"direction": "down", "amount": 1} if verb is Verb.SCROLL else {}
    args = {"text": "x"} if verb is Verb.FIND else args
    d = judge(act(verb, None, bundle=CURSOR, **args), View(button("Details")))
    assert d.outcome is Outcome.ALLOW, (d.rule_ids, d.reasons)
    assert f"note:{HIGH}" in d.reasons


def test_bring_forward_into_a_password_manager_denies() -> None:
    d = judge(act(Verb.BRING_FORWARD, None, bundle=ONE_PASSWORD), View(button("Details")))
    assert d.outcome is Outcome.DENY and DENY_PM in d.rule_ids  # policy 2026-12-23


def test_a_tab_or_plain_text_in_a_terminal_still_just_runs() -> None:
    for text in ("ls -la", "a\tb"):
        d = put(area("Shell"), text, ITERM)
        assert d.outcome is Outcome.ALLOW and f"note:{HIGH}" in d.reasons, (text, d.rule_ids)


@pytest.mark.parametrize("combo", ["ctrl+c", "ctrl+r", "cmd+t", "cmd+k"])
def test_other_terminal_shortcuts_just_run(combo: str) -> None:
    d = keys(combo, area("Shell"), ITERM)
    assert d.outcome is Outcome.ALLOW, (combo, d.rule_ids, d.reasons)


def test_long_text_reads_the_floors_bidi_set() -> None:
    from hc.safety import long_text, name_floor

    assert long_text.BIDI_CONTROLS == name_floor.BIDI_CONTROLS
