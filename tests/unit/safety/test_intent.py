"""F012: intent classification (docs/sprints/F012.md, rev 3)."""

import pytest

from hc.core.action import Action, IntentClass, Verb
from hc.core.ids import ActionId, AgentId
from hc.core.match import lookalikes
from hc.core.refs import AgentRef, AppRef
from hc.lang.parser import Command, parse_line
from hc.safety.intent import CREDENTIAL_WORDS, TAP_STEMS, TargetInfo, classify
from unit.safety.support import AREA, BUTTON, FIELD, IC, Broken, Stub, _FakeCommand, run, tap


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
    # bring_forward (F053), file (ADR 0079) and integration (ADR 0085) are runtime-only: no planner line
    runtime = {"bring_forward", "file", "integration"}
    assert {line.split()[0] for line in VERB_LINES} == {v.value for v in Verb} - runtime
    for line, intent in VERB_LINES.items():
        assert run(line, e1=TargetInfo(BUTTON, "Large")).intent is intent, line


@pytest.mark.parametrize(("intent", "word"), [(i, w) for i, words in TAP_STEMS for w in words])
def test_every_tap_stem(intent: IntentClass, word: str) -> None:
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
    ("Sender info", IC.SEND), ("Resend", IC.SEND), ("log-out", IC.QUIT), ("check  out", IC.SPEND),
]  # fmt: skip


@pytest.mark.parametrize(("label", "intent"), SPOOFS)
def test_normalisation_and_word_boundaries(label: str, intent: IntentClass) -> None:
    assert tap(label) is intent


def test_every_lookalike_spells_its_stems() -> None:
    table = lookalikes()
    stems = [(i, w) for i, words in TAP_STEMS for w in words if w.isalpha()]
    checked = 0
    for fake, real in table.items():
        for intent, word in stems:
            if real.lower() in word and real.isalpha():
                spoofed = word.replace(real.lower(), fake, 1)
                assert tap(spoofed) is intent, (hex(ord(fake)), word)
                checked += 1
    assert checked > 1000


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


@pytest.mark.parametrize("mode", ["raise", "junk"])
@pytest.mark.parametrize("line", ["tap e1", 'put e1 "x"', 'pick e1 "x"', "keys space", "keys a"])
def test_a_broken_resolver_means_unknown_target(mode: str, line: str) -> None:
    cmd = parse_line(line, 1)
    assert isinstance(cmd, Command)
    result = classify(cmd, Broken(mode))
    assert result.needs_confirm and any("resolver-error" in r for r in result.reasons)


@pytest.mark.parametrize("mode", ["raise", "junk"])
@pytest.mark.parametrize("line", ["keys return", "keys delete"])
def test_a_broken_resolver_never_lowers_return_or_delete(mode: str, line: str) -> None:
    cmd = parse_line(line, 1)
    assert isinstance(cmd, Command)
    assert classify(cmd, Broken(mode)).needs_confirm


def test_core_actions_classify_too() -> None:
    agent = AgentRef(id=AgentId("agt_1"), name="A")
    app = AppRef(bundle_id="com.apple.Mail", pid=1, name="Mail")
    action = Action(id=ActionId("act_1"), agent=agent, app=app, verb=Verb.TAP, target="e1")
    assert classify(action, Stub(e1=TargetInfo(BUTTON, "Send"))).intent is IC.SEND


# --- rev 3 (evaluator + security review round) ---------------------------------------------------------


@pytest.mark.parametrize(
    "label",
    [
        "S\u0435\u0578d",
        "P\u0585st",
        "Lo\u0261 out",
        "\u03f2heckout",
        "\u13dcend",
        "Se\u3164nd",
        "Log\u2011out",
        "Log\u2013out",
        "Se\u115fnd",
    ],
)
def test_evaluator_spoofs_are_caught(label: str) -> None:
    assert run("tap e1", e1=TargetInfo(BUTTON, label)).needs_confirm


@pytest.mark.parametrize(
    ("label", "intent"),
    [
        ("Forward", IC.SEND),
        ("Transfer \u00a35", IC.SPEND),
        ("Don't Save", IC.DELETE),
        ("Don\u2019t Save", IC.DELETE),
        ("Uninstall", IC.DELETE),
        ("Confirm payment", IC.SPEND),
        ("Payment", IC.SPEND),
        ("Removing", IC.DELETE),
        ("Move to Bin", IC.DELETE),
        ("Close", IC.CLOSE),  # F195: closing is not quitting
        ("Withdraw", IC.SPEND),
        ("Reply all", IC.SEND),
    ],
)
def test_vocabulary(label: str, intent: IntentClass) -> None:
    assert tap(label) is intent


@pytest.mark.parametrize(
    "label",
    ["\u9001\u4fe1", "\u0423\u0434\u0430\u043b\u0438\u0442\u044c", "\u062d\u0630\u0641", "\u524a\u9664"],
)
def test_labels_the_keyword_sets_cannot_read_confirm(label: str) -> None:
    result = run("tap e1", e1=TargetInfo(BUTTON, label))
    assert result.needs_confirm


@pytest.mark.parametrize("text", ["hi\rthere", "hi\x0bx", "hi\x85x", "hi\u2028x", "hi\u2029x", "a\x1cb"])
def test_every_line_break_needs_confirm(text: str) -> None:
    agent = AgentRef(id=AgentId("agt_1"), name="A")
    app = AppRef(bundle_id="com.apple.Mail", pid=1, name="Mail")
    action = Action(
        id=ActionId("act_1"), agent=agent, app=app, verb=Verb.PUT, target="e1", args={"text": text}
    )
    result = classify(action, Stub(e1=TargetInfo(AREA, "Body")))
    assert result.needs_confirm and "newline-in-text" in result.reasons


@pytest.mark.parametrize("verb", ["drag", 42, None, "PUT"])
def test_unknown_verbs_confirm_and_never_raise(verb: object) -> None:
    result = classify(_FakeCommand(verb), Stub(e1=TargetInfo(BUTTON, "Open")))  # type: ignore[arg-type]
    assert result.needs_confirm and "unknown-verb" in result.reasons


def test_string_verb_that_names_a_real_verb_is_classified() -> None:
    result = classify(_FakeCommand("tap"), Stub(e1=TargetInfo(BUTTON, "Send")))  # type: ignore[arg-type]
    assert result.intent is IC.SEND


def test_truthy_secure_counts_as_secure() -> None:
    assert run('put e1 "x"', e1=TargetInfo(FIELD, "Notes", secure=1)).intent is IC.CREDENTIAL  # type: ignore[arg-type]


def test_oversized_and_unlabelled_fields_confirm() -> None:
    assert run('put e1 "x"', e1=TargetInfo(FIELD, "x" * 5000)).needs_confirm
    assert run('put e1 "x"', e1=TargetInfo(FIELD)).needs_confirm
    assert run("tap e1", e1=TargetInfo(BUTTON, "Open " + "x" * 5000)).needs_confirm


@pytest.mark.timing
def test_huge_fields_stay_fast() -> None:
    import time

    big = TargetInfo(BUTTON, "y" * 6_000_000, "z" * 6_000_000)
    start = time.perf_counter()
    run("tap e1", e1=big)
    assert time.perf_counter() - start < 0.5


def test_known_gap_latin_script_non_english_labels_read_as_plain_words() -> None:
    # Documented gap (contract rev 3): localised keyword sets are a proposed feature.
    assert not run("tap e1", e1=TargetInfo(BUTTON, "Supprimer d\u00e9finitivement")).needs_confirm


@pytest.mark.parametrize(
    ("label", "intent"),
    [("Unsend", IC.DELETE), ("Overwrite", IC.DELETE), ("Reset", IC.DELETE), ("Invite", IC.SEND),
     ("Call", IC.SEND), ("FaceTime", IC.SEND), ("Upload", IC.SEND), ("Report", IC.SEND),
     ("Mark as spam", IC.SEND), ("Calendar", IC.NAVIGATE)],
)  # fmt: skip
def test_round_two_vocabulary(label: str, intent: IntentClass) -> None:
    assert tap(label) is intent


@pytest.mark.parametrize("label", ["New Passwords", "API Tokens", "Client Secrets", "Enter PINs"])
def test_credential_plurals(label: str) -> None:
    assert run('put e1 "x"', e1=TargetInfo(FIELD, label)).intent is IC.CREDENTIAL


def test_narrow_spaces_inside_words_are_dropped() -> None:
    assert tap("Se d") is IC.NAVIGATE  # hair space inside a different word stays harmless
    assert tap("Se nd") is IC.SEND


def test_huge_put_text_confirms() -> None:
    agent = AgentRef(id=AgentId("agt_1"), name="A")
    app = AppRef(bundle_id="com.apple.Notes", pid=1, name="Notes")
    action = Action(id=ActionId("act_1"), agent=agent, app=app, verb=Verb.PUT, target="e1",
                    args={"text": "x" * 10_000_000})  # fmt: skip
    result = classify(action, Stub(e1=TargetInfo(AREA, "Body")))
    assert result.needs_confirm and "oversized-text" in result.reasons


def test_objects_without_verb_never_raise() -> None:
    assert classify(object(), Stub()).needs_confirm  # type: ignore[arg-type]


# --- rev 3, round 3 ------------------------------------------------------------------------------------

NARROW_SPACES = [chr(c) for c in [*range(0x2000, 0x200B), 0x202F, 0x205F]]
MULTI_WORD = [(i, w) for i, words in TAP_STEMS for w in words if " " in w]
CREDENTIAL_PHRASES = [w for w in CREDENTIAL_WORDS if " " in w]


@pytest.mark.parametrize("space", NARROW_SPACES)
def test_narrow_spaces_never_hide_multi_word_phrases(space: str) -> None:
    for intent, phrase in MULTI_WORD:
        assert tap(phrase.replace(" ", space).title()) is intent, (hex(ord(space)), phrase)
    for phrase in CREDENTIAL_PHRASES:
        label = phrase.replace(" ", space).title()
        assert run('put e1 "x"', e1=TargetInfo(FIELD, label)).intent is IC.CREDENTIAL, (
            hex(ord(space)),
            phrase,
        )


@pytest.mark.parametrize("label", ["x Delete", "$5 Pay", "Se nd", "Sign out"])
def test_narrow_spaces_are_read_both_ways(label: str) -> None:
    assert run("tap e1", e1=TargetInfo(BUTTON, label)).needs_confirm


@pytest.mark.parametrize(
    "target",
    [TargetInfo(BUTTON, near="Message to Sam"), TargetInfo(BUTTON, value="1"), TargetInfo(BUTTON, "x"),
     TargetInfo(BUTTON, "×", near="Draft")],
)  # fmt: skip
def test_near_text_and_values_do_not_name_an_icon_button(target: TargetInfo) -> None:
    for line in ("tap e1", "keys space"):
        result = run(line, focus=target, e1=target)
        assert result.needs_confirm and "unlabelled-target" in result.reasons, line


def test_oversized_combo_and_pick_item_confirm() -> None:
    combo = _FakeCommand(Verb.KEYS, None, {"combo": "shift+" * 33 + "a+return"})
    assert classify(combo, Stub(TargetInfo(AREA, "Body"))).needs_confirm  # type: ignore[arg-type]
    pick = _FakeCommand(Verb.PICK, "e1", {"item": "a" * 4096 + " Delete"})
    assert classify(pick, Stub(e1=TargetInfo("AXPopUpButton", "Menu"))).needs_confirm  # type: ignore[arg-type]
