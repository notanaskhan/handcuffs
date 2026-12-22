"""F012: intent classification keys (docs/sprints/F012.md, rev 3)."""

import random
from typing import Any

import pytest

from hc.core.action import IntentClass, Verb
from hc.lang.parser import Command, parse_line
from hc.safety.intent import Classification, TargetInfo, classify
from unit.safety.support import AREA, BUTTON, FIELD, IC, Broken, Stub, _FakeCommand, run

COMBOS = [
    ("cmd+q", IC.QUIT), ("q+cmd", IC.QUIT), ("command+q", IC.QUIT), ("cmd++q", IC.QUIT),
    ("cmd+alt+escape", IC.QUIT), ("option+cmd+esc", IC.QUIT), ("alt+cmd+escape", IC.QUIT),
    ("cmd+shift+q", IC.QUIT), ("cmd+alt+shift+q", IC.QUIT), ("ctrl+cmd+q", IC.QUIT),
    ("cmd+w", IC.CLOSE), ("cmd+shift+w", IC.CLOSE), ("cmd+alt+w", IC.CLOSE),  # F195: closing is not quitting
    ("cmd+delete", IC.DELETE), ("cmd+backspace", IC.DELETE),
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
    ("return", TargetInfo(BUTTON, "Pay"), IC.SEND, True),
    ("return", TargetInfo(BUTTON, "Cancel"), IC.SEND, True),
    ("return", TargetInfo(AREA, "Message"), IC.SEND, True),
    ("return", None, IC.SEND, True),
    ("backspace", TargetInfo(FIELD, "Search"), IC.TYPE, False),
    ("space", TargetInfo("AXSecureTextField", "PIN"), IC.CREDENTIAL, True),
]


@pytest.mark.parametrize(("key", "focus", "intent", "confirm"), FOCUS_CASES)
def test_focus_dependent_keys(key: str, focus: TargetInfo | None, intent: IntentClass, confirm: bool) -> None:
    result = run(f"keys {key}", focus=focus)
    assert (result.intent, result.needs_confirm) == (intent, confirm)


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


@pytest.mark.parametrize(
    ("combo", "intent"),
    [
        ("cmd+alt+delete", IC.DELETE),
        ("cmd+alt+shift+delete", IC.DELETE),
        ("ctrl+cmd+delete", IC.DELETE),
        ("fn+forwarddelete", IC.DELETE),
        ("cmd+alt+q", IC.QUIT),
        ("cmd+ctrl+w", IC.QUIT),
        ("alt+shift+cmd+w", IC.QUIT),
        ("cmd+alt+shift+escape", IC.QUIT),
        ("alt+return", IC.SEND),
        ("shift+return", IC.SEND),
        ("fn+return", IC.SEND),
        ("cmd+alt+return", IC.SEND),
        ("cmd+shift+return", IC.SEND),
        ("cmd+shift+x", IC.DELETE),
    ],
)
def test_extra_modifiers_never_escape(combo: str, intent: IntentClass) -> None:
    result = run(f"keys {combo}")
    assert result.intent is intent and result.needs_confirm


@pytest.mark.parametrize("role", ["AXButton", "AXGroup", "AXWebArea", "AXRow", "AXTextArea", None])
def test_return_always_confirms_as_send(role: str | None) -> None:
    focus = TargetInfo(role, "Cancel") if role else None
    result = run("keys return", focus=focus)
    assert result.intent is IC.SEND and result.needs_confirm


@pytest.mark.parametrize("combo", ["cmd+alt+k", "ctrl+x", "cmd+p", "cmd+s", "alt+3", "f5", "cmd+e"])
def test_unlisted_combos_confirm(combo: str) -> None:
    assert run(f"keys {combo}").needs_confirm


@pytest.mark.parametrize(
    "combo", ["cmd+c", "cmd+a", "cmd+f", "cmd+z", "cmd+shift+z", "up", "shift+tab", "escape"]
)
def test_listed_safe_combos_do_not_confirm(combo: str) -> None:
    assert not run(f"keys {combo}").needs_confirm


def test_plain_letters_type_into_fields_but_confirm_as_app_shortcuts() -> None:
    assert run("keys a", focus=TargetInfo(FIELD, "Search")) == Classification(
        IC.TYPE, False, ("keys:type:a",)
    )
    assert run("keys shift+3", focus=TargetInfo("AXRow", "Message")).needs_confirm
    assert run("keys a").needs_confirm


@pytest.mark.parametrize("bad", [TargetInfo(role=["x"]), TargetInfo(label=7), TargetInfo(near=b"x")])  # type: ignore[arg-type]
def test_malformed_target_info_is_a_resolver_error(bad: TargetInfo) -> None:
    for line in ("tap e1", "keys space"):
        result = run(line, focus=bad, e1=bad)
        assert result.needs_confirm and any("resolver-error" in r for r in result.reasons)


# --- rev 3, round 2 (evaluator + security review) ------------------------------------------------------


UNLABELLED = [None, "", "\u200b", "\U0001f5d1"]


@pytest.mark.parametrize("label", UNLABELLED)
@pytest.mark.parametrize("line", ["tap e1", "keys space"])
def test_unlabelled_targets_confirm(label: str | None, line: str) -> None:
    target = TargetInfo("AXButton", label)
    result = run(line, focus=target, e1=target)
    assert result.needs_confirm and "unlabelled-target" in result.reasons


@pytest.mark.parametrize("label", UNLABELLED)
def test_unlabelled_popup_with_a_blank_item_confirms(label: str | None) -> None:
    cmd = _FakeCommand(Verb.PICK, "e1", {"item": "\u200b"})
    result = classify(cmd, Stub(e1=TargetInfo("AXPopUpButton", label)))  # type: ignore[arg-type]
    assert result.needs_confirm and "unlabelled-target" in result.reasons


def test_image_and_unlabelled_popup_confirm() -> None:
    assert run("tap e1", e1=TargetInfo("AXImage")).needs_confirm
    assert run('pick e1 "Large"', e1=TargetInfo("AXPopUpButton")).needs_confirm is False  # item names it
    assert run('pick e1 "Delete"', e1=TargetInfo("AXPopUpButton")).intent is IC.DELETE


class _NoFocus:
    def resolve(self, ref: str) -> TargetInfo | None:
        return TargetInfo("AXButton", "Open")


@pytest.mark.parametrize("line", ["keys space", "keys delete", "keys a", "keys cmd+v"])
def test_a_resolver_without_focused_never_raises(line: str) -> None:
    cmd = parse_line(line, 1)
    assert isinstance(cmd, Command)
    assert classify(cmd, _NoFocus()).needs_confirm  # type: ignore[arg-type]


@pytest.mark.parametrize("combo", ["f11", "fn+f12", "shift+f5"])
def test_function_keys_confirm_even_while_typing(combo: str) -> None:
    assert run(f"keys {combo}", focus=TargetInfo(AREA, "Body")).needs_confirm


def test_cmd_v_confirms_outside_text_fields_and_cmd_down_confirms() -> None:
    assert not run("keys cmd+v", focus=TargetInfo(AREA, "Body")).needs_confirm
    assert run("keys cmd+v", focus=TargetInfo("AXRow", "File")).needs_confirm
    assert run("keys cmd+down").needs_confirm
    assert not run("keys cmd+up").needs_confirm


@pytest.mark.parametrize("label", ["Button", "icon", "IMG", "paperplane.fill", "arrow.up.circle.fill"])
def test_placeholder_and_symbol_name_labels_count_as_unlabelled(label: str) -> None:
    result = run("tap e1", e1=TargetInfo("AXButton", label))
    assert result.needs_confirm and "unlabelled-target" in result.reasons
