"""F012: intent classification (docs/sprints/F012.md, rev 2)."""

import random
from typing import Any

import pytest

from hc.core.action import Action, IntentClass, Verb
from hc.core.ids import ActionId, AgentId
from hc.core.refs import AgentRef, AppRef
from hc.lang.parser import Command, parse_line
from hc.safety.intent import CREDENTIAL_WORDS, TAP_KEYWORDS, Classification, TargetInfo, classify
from hc.safety.text import LOOKALIKES

IC = IntentClass
BUTTON, FIELD, AREA = "AXButton", "AXTextField", "AXTextArea"


class Stub:
    def __init__(self, focus: TargetInfo | None = None, **targets: TargetInfo) -> None:
        self.targets, self.focus = targets, focus

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.targets.get(ref)

    def focused(self) -> TargetInfo | None:
        return self.focus


def run(line: str, focus: TargetInfo | None = None, **targets: TargetInfo) -> Classification:
    cmd = parse_line(line, 1)
    assert isinstance(cmd, Command), cmd
    return classify(cmd, Stub(focus, **targets))


def tap(label: str) -> IntentClass:
    return run("tap e1", e1=TargetInfo(BUTTON, label)).intent


def test_feature_steps() -> None:
    assert tap("Send") is IC.SEND
    assert run("keys cmd+q").intent is IC.QUIT
    assert run("keys cmd+delete").intent is IC.DELETE
    assert tap("Move to Trash") is IC.DELETE
    put = run('put e1 "a\\nb"', e1=TargetInfo(AREA, "Body"))
    assert put.intent is IC.TYPE and put.needs_confirm and "newline-in-text" in put.reasons
    assert run('put e1 "x"', e1=TargetInfo(FIELD, "Password")).intent is IC.CREDENTIAL
    send = TargetInfo(BUTTON, "Send")
    assert run("tap e1 # harmless", e1=send) == run("tap e1", e1=send)


VERB_LINES = {
    "tap e1": IC.NAVIGATE, 'put e1 "x"': IC.TYPE, "keys cmd+n": IC.NAVIGATE, "scroll e1 down": IC.NAVIGATE,
    'pick e1 "Large"': IC.NAVIGATE, 'find "x"': IC.READ, 'launch "Safari"': IC.LAUNCH, "wait 10": IC.READ,
    "look": IC.READ, 'ask "?"': IC.READ, 'say "hi"': IC.READ, 'done "ok"': IC.READ, 'fail "no"': IC.READ,
}  # fmt: skip


def test_every_verb_has_a_class() -> None:
    assert {line.split()[0] for line in VERB_LINES} == {v.value for v in Verb}
    for line, intent in VERB_LINES.items():
        assert run(line, e1=TargetInfo(BUTTON, "Large")).intent is intent, line


@pytest.mark.parametrize(("intent", "word"), [(i, w) for i, words in TAP_KEYWORDS for w in words])
def test_every_tap_keyword(intent: IntentClass, word: str) -> None:
    result = run("tap e1", e1=TargetInfo(BUTTON, word.title()))
    assert result.intent is intent and result.needs_confirm


@pytest.mark.parametrize("word", CREDENTIAL_WORDS)
def test_every_credential_word(word: str) -> None:
    result = run('put e1 "1234"', e1=TargetInfo(FIELD, f"Enter {word}"))
    assert result.intent is IC.CREDENTIAL and result.needs_confirm


def test_precedence_most_consequential_wins() -> None:
    assert tap("Delete and Send") is IC.DELETE
    assert tap("Buy and send") is IC.SPEND


SPOOFS = [
    ("Se​nd", IC.SEND), ("Ѕеnd", IC.SEND), ("ＳＥＮＤ", IC.SEND),
    ("sEnD", IC.SEND), ("De‮lete", IC.DELETE), ("Pаy", IC.SPEND), ("Sénd", IC.SEND),
    ("S̵end", IC.SEND), ("ꜱᴇɴᴅ", IC.SEND), ("Quıt", IC.QUIT),
    ("Sender info", IC.NAVIGATE), ("Resend", IC.NAVIGATE), ("log-out", IC.QUIT), ("check  out", IC.SPEND),
]  # fmt: skip


@pytest.mark.parametrize(("label", "intent"), SPOOFS)
def test_normalisation_and_word_boundaries(label: str, intent: IntentClass) -> None:
    assert tap(label) is intent


def test_every_lookalike_spells_its_keywords() -> None:
    keywords = [(i, w) for i, words in TAP_KEYWORDS for w in words]
    checked = 0
    for fake, real in LOOKALIKES.items():
        for intent, word in keywords:
            if real.lower() in word:
                spoofed = word.replace(real.lower(), fake, 1)
                assert tap(spoofed) is intent, (fake, word)
                checked += 1
    assert checked > 100


def test_put_ignores_the_field_value() -> None:
    area = TargetInfo(AREA, "Message", value="remember the password and token")
    assert run('put e1 "hello"', e1=area).intent is IC.TYPE


def test_value_and_near_count_for_taps() -> None:
    assert run("tap e1", e1=TargetInfo(BUTTON, None, "Submit")).intent is IC.SEND
    assert run("tap e1", e1=TargetInfo(BUTTON, None, None, "Pay now")).intent is IC.SPEND


def test_pick_matches_its_item() -> None:
    assert run('pick e9 "Move to Trash"', e9=TargetInfo("AXPopUpButton", "Actions")).intent is IC.DELETE
    assert run('pick e9 "Delete"').intent is IC.DELETE  # unknown popup, dangerous item


@pytest.mark.parametrize("line", ["tap e9", 'put e9 "x"', 'pick e9 "Large"'])
def test_unknown_target_needs_confirm(line: str) -> None:
    result = run(line)
    assert result.needs_confirm and "unknown-target" in result.reasons


@pytest.mark.parametrize("line", ["tap e1", 'put e1 "x"', 'pick e1 "x"', "scroll e1 down"])
def test_secure_targets_are_credentials_for_targeted_verbs(line: str) -> None:
    for target in (TargetInfo(FIELD, "Notes", secure=True), TargetInfo("AXSecureTextField", "Notes")):
        result = run(line, e1=target)
        if line.startswith("scroll"):
            assert result.intent is IC.NAVIGATE  # scroll classifies by verb
        else:
            assert result.intent is IC.CREDENTIAL and result.needs_confirm


COMBOS = [
    ("cmd+q", IC.QUIT), ("q+cmd", IC.QUIT), ("command+q", IC.QUIT), ("cmd++q", IC.QUIT),
    ("cmd+alt+escape", IC.QUIT), ("option+cmd+esc", IC.QUIT), ("alt+cmd+escape", IC.QUIT), ("cmd+w", IC.QUIT),
    ("cmd+shift+q", IC.QUIT), ("cmd+alt+shift+q", IC.QUIT), ("ctrl+cmd+q", IC.QUIT), ("cmd+shift+w", IC.QUIT),
    ("cmd+alt+w", IC.QUIT), ("cmd+delete", IC.DELETE), ("cmd+backspace", IC.DELETE),
    ("shift+delete", IC.DELETE),
    ("fn+delete", IC.DELETE), ("cmd+del", IC.DELETE), ("cmd+d", IC.DELETE), ("cmd+x", IC.DELETE),
    ("cmd+return", IC.SEND), ("cmd+enter", IC.SEND), ("ctrl+enter", IC.SEND), ("cmd+shift+d", IC.SEND),
    ("cmd+v", IC.TYPE), ("cmd+n", IC.NAVIGATE), ("a", IC.NAVIGATE),
]  # fmt: skip


@pytest.mark.parametrize(("combo", "intent"), COMBOS)
def test_key_combos_any_order_and_alias(combo: str, intent: IntentClass) -> None:
    assert run(f"keys {combo}").intent is intent


def test_unknown_key_names_need_confirm() -> None:
    result = run("keys cmd+launchpad")
    assert result.needs_confirm and "keys:unknown-key" in result.reasons


FOCUS_CASES = [
    ("delete", TargetInfo(AREA, "Body"), IC.TYPE, False),
    ("delete", TargetInfo("AXRow", "Inbox message"), IC.DELETE, True),
    ("delete", None, IC.DELETE, True),
    ("space", TargetInfo(BUTTON, "Delete"), IC.DELETE, True),
    ("space", TargetInfo(BUTTON, "Open"), IC.NAVIGATE, False),
    ("space", None, IC.NAVIGATE, True),
    ("return", TargetInfo(BUTTON, "Pay"), IC.SPEND, True),
    ("return", TargetInfo(AREA, "Message"), IC.SEND, True),
    ("return", None, IC.SEND, True),
    ("backspace", TargetInfo(FIELD, "Search"), IC.TYPE, False),
    ("space", TargetInfo("AXSecureTextField", "PIN"), IC.CREDENTIAL, True),
]


@pytest.mark.parametrize(("key", "focus", "intent", "confirm"), FOCUS_CASES)
def test_focus_dependent_keys(key: str, focus: TargetInfo | None, intent: IntentClass, confirm: bool) -> None:
    result = run(f"keys {key}", focus=focus)
    assert (result.intent, result.needs_confirm) == (intent, confirm)


class Broken:
    def __init__(self, mode: str) -> None:
        self.mode = mode

    def resolve(self, ref: str) -> Any:
        if self.mode == "raise":
            raise RuntimeError("boom")
        return "not a TargetInfo"

    def focused(self) -> Any:
        return self.resolve("")


@pytest.mark.parametrize("mode", ["raise", "junk"])
@pytest.mark.parametrize("line", ["tap e1", 'put e1 "x"', 'pick e1 "x"', "keys return", "keys space"])
def test_a_broken_resolver_means_unknown_target(mode: str, line: str) -> None:
    cmd = parse_line(line, 1)
    assert isinstance(cmd, Command)
    result = classify(cmd, Broken(mode))
    assert result.needs_confirm and any("resolver-error" in r for r in result.reasons)


def test_core_actions_classify_too() -> None:
    agent = AgentRef(id=AgentId("agt_1"), name="A")
    app = AppRef(bundle_id="com.apple.Mail", pid=1, name="Mail")
    action = Action(id=ActionId("act_1"), agent=agent, app=app, verb=Verb.TAP, target="e1")
    assert classify(action, Stub(e1=TargetInfo(BUTTON, "Send"))).intent is IC.SEND


def test_reasons_never_carry_screen_text() -> None:
    marker = "zqxj-unique-label"
    for line in ("tap e1", 'put e1 "x"', 'pick e1 "x"', "keys space"):
        target = TargetInfo(BUTTON, f"Send {marker}", f"{marker} value", marker)
        result = run(line, focus=target, e1=target)
        assert all(marker not in reason for reason in result.reasons)


def test_fuzz_never_raises() -> None:
    rng = random.Random(5)
    templates = ["tap e1", 'put e1 "{t}"', 'put e1 "{t}" replace', "keys {k}", "scroll e1 down {n}",
                 'pick e1 "{t}"', 'find "{t}"', 'launch "{t}"', "wait {n}", "look", 'ask "{t}"', 'say "{t}"',
                 'done "{t}"', 'fail "{t}"']  # fmt: skip
    words = ["Send", "Pay now", "x", "Password", "Delete all", "café", "Sеnd"]
    keys = ["cmd+q", "return", "cmd+n", "shift+delete", "a", "cmd+alt+escape", "space", "delete", "zzz"]
    texts = [None, "", "Send", "Pay", "Password", "‮", "ＳＥＮＤ", "x" * 2000, "Śend"]
    roles = [None, BUTTON, FIELD, AREA, "AXSecureTextField"]
    for _ in range(3000):
        line = rng.choice(templates).format(t=rng.choice(words), k=rng.choice(keys), n=rng.randint(1, 60))
        cmd = parse_line(line, 1)
        assert isinstance(cmd, Command), line
        target = TargetInfo(rng.choice(roles), rng.choice(texts), rng.choice(texts), rng.choice(texts),
                            rng.random() < 0.1)  # fmt: skip
        resolver: Any = rng.choice([Stub(target, e1=target), Stub(), Broken("raise"), Broken("junk")])
        result = classify(cmd, resolver)
        assert isinstance(result.intent, IntentClass) and all(isinstance(r, str) for r in result.reasons)
