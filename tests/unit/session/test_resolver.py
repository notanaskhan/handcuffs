"""F030 Rev 2 items 1 and 3: the shown-view resolver (trimmed rows, table_gen, fingerprint, stale focus)."""

import pytest

from hc.core.action import Verb
from hc.observe.table import ElementTable, Row
from hc.safety.intent import TargetInfo
from hc.session.resolver import KEEPS_FOCUS, ShownResolver
from unit.session.run_support import action

ROWS = (
    Row("e1", "AXButton", "New Note", fingerprint="fp_00000000000000a1"),
    Row("e2", "AXButton", "Send", fingerprint="fp_00000000000000a2"),
    Row("e7", "AXTextArea", None, "draft", "Shopping", flags=frozenset({"enabled", "focused", "editable"}),
        fingerprint="fp_0123456789abcdef"),
    Row("e9", "AXTextField", "Password", "x", secure=True, fingerprint="fp_00000000000000b2"),
)  # fmt: skip
TABLE = ElementTable(41, "Notes", "Shopping", True, "ok", "ax_rich", ROWS)


def loaded(shown: frozenset[str] = frozenset({"e1", "e7", "e9"})) -> ShownResolver:
    resolver = ShownResolver()
    resolver.load(TABLE, shown)
    return resolver


def test_trimmed_row_is_unknown_everywhere() -> None:
    resolver = loaded()
    assert not resolver.knows("e2")
    assert resolver.resolve("e2") is None
    with pytest.raises(KeyError):
        resolver.fingerprint("e2")
    assert not resolver.knows("e99") and resolver.resolve("e99") is None


def test_table_gen_and_fingerprint_match_the_observation() -> None:
    resolver = loaded()
    assert resolver.table_gen() == 41
    for row in ROWS:
        if resolver.knows(row.ref):
            assert resolver.fingerprint(row.ref) == row.fingerprint


def test_resolve_and_focus_and_secure_value_hidden() -> None:
    resolver = loaded()
    assert resolver.resolve("e1") == TargetInfo("AXButton", "New Note", None, None, False)
    focused = resolver.focused()
    assert focused is not None and focused.role == "AXTextArea" and focused.near == "Shopping"
    secure = resolver.resolve("e9")
    assert secure is not None and secure.secure and secure.value is None


def test_nothing_loaded_knows_nothing() -> None:
    resolver = ShownResolver()
    assert resolver.resolve("e1") is None and resolver.focused() is None and not resolver.knows("e1")
    with pytest.raises(LookupError):
        resolver.table_gen()


@pytest.mark.parametrize("combo", ["tab", "shift+tab", "up", "down", "left", "right", "cmd+left", "pageup",
                                   "home", "end", "escape", "ctrl+tab", "cmd+`"])  # fmt: skip
def test_focus_moving_keys_make_focus_stale(combo: str) -> None:
    resolver = loaded()
    resolver.after(action(Verb.KEYS, combo=combo))
    assert resolver.focused() is None and resolver.focus_stale


@pytest.mark.parametrize("verb", [Verb.TAP, Verb.PUT, Verb.PICK, Verb.LAUNCH])
def test_actions_that_can_move_focus_make_it_stale(verb: Verb) -> None:
    resolver = loaded()
    resolver.after(action(verb, "e1" if verb is not Verb.LAUNCH else None))
    assert resolver.focused() is None


# Security review MEDIUM: every app-touching action makes focus stale, shortcuts and space/return included.
@pytest.mark.parametrize("combo", ["space", "return", "cmd+l", "cmd+f", "cmd+n", "cmd+a", "cmd+c", "delete",
                                   "shift+a", "ctrl+a", "alt+a", "fn+a", "f5", "a+b"])  # fmt: skip
def test_every_other_key_makes_focus_stale(combo: str) -> None:
    resolver = loaded()
    resolver.after(action(Verb.KEYS, combo=combo))
    assert resolver.focused() is None


@pytest.mark.parametrize("verb", [Verb.SCROLL, Verb.LOOK, Verb.FIND, Verb.SAY])
def test_scroll_look_find_and_exempt_verbs_keep_focus(verb: Verb) -> None:
    resolver = loaded()
    resolver.after(action(verb))
    assert resolver.focused() is not None


def test_ask_marks_focus_stale() -> None:
    """F179 (c): an ask waits for the user's answer; the app may move focus meanwhile."""
    assert Verb.ASK not in KEEPS_FOCUS and Verb.WAIT not in KEEPS_FOCUS
    resolver = loaded()
    resolver.after(action(Verb.ASK, text="which one?"))
    assert resolver.focused() is None


def test_focused_fingerprint_is_the_observed_one_even_when_stale() -> None:
    resolver = loaded()
    observed = resolver.focused_fingerprint()
    assert observed is not None
    resolver.after(action(Verb.TAP, "e1"))
    assert resolver.focused() is None and resolver.focused_fingerprint() == observed
    resolver.clear()
    assert resolver.focused_fingerprint() is None


def test_only_one_character_per_observation_is_judged_with_known_focus() -> None:
    # Re-check LOW: multi-character text must use `put <ref>`, which names and re-checks its target.
    resolver = loaded()
    assert resolver.focused() is not None  # `keys h` is judged with the field focused
    resolver.after(action(Verb.KEYS, combo="h"))
    assert resolver.focused() is None  # `keys i` is judged with unknown focus
    resolver.load(TABLE, frozenset({"e7"}))  # a new observation allows one again
    assert resolver.focused() is not None


def test_second_character_is_judged_with_unknown_focus() -> None:
    resolver = loaded()
    resolver.after(action(Verb.KEYS, combo="h"))
    resolver.after(action(Verb.KEYS, combo="i"))
    assert resolver.focused() is None and resolver.focus_stale


def test_wait_makes_focus_stale() -> None:
    # Re-check LOW: anything can happen in the app while the agent waits.
    resolver = loaded()
    assert resolver.focused() is not None
    resolver.after(action(Verb.WAIT, ms=2))  # nothing before it: the wait alone makes focus stale
    assert resolver.focused() is None


BUTTON = Row(
    "e5", "AXButton", "Open", flags=frozenset({"enabled", "focused"}), fingerprint="fp_00000000000000c5"
)


def one_row(row: Row) -> ShownResolver:
    resolver = ShownResolver()
    resolver.load(ElementTable(1, "Notes", None, True, "ok", "ax_rich", (row,)), frozenset({row.ref}))
    return resolver


def test_space_on_a_focused_button_makes_focus_stale() -> None:
    resolver = one_row(BUTTON)
    assert resolver.focused() is not None  # the first space is judged with the button focused
    resolver.after(action(Verb.KEYS, combo="space"))
    assert resolver.focused() is None  # the second space is judged with unknown focus


def test_a_single_letter_shortcut_on_a_button_makes_focus_stale() -> None:
    resolver = one_row(BUTTON)
    resolver.after(action(Verb.KEYS, combo="o"))
    assert resolver.focused() is None


def test_a_character_into_a_secure_focused_field_makes_focus_stale() -> None:
    secure = Row("e9", "AXSecureTextField", "Password", flags=frozenset({"enabled", "focused", "editable"}),
                 secure=True, fingerprint="fp_00000000000000b2")  # fmt: skip
    resolver = one_row(secure)
    resolver.after(action(Verb.KEYS, combo="a"))
    assert resolver.focused() is None


def test_after_stale_a_character_stays_stale() -> None:
    resolver = loaded()
    resolver.after(action(Verb.KEYS, combo="cmd+l"))
    resolver.after(action(Verb.KEYS, combo="a"))
    assert resolver.focused() is None


def test_a_new_turn_clears_the_stale_mark() -> None:
    resolver = loaded()
    resolver.after(action(Verb.KEYS, combo="tab"))
    resolver.load(TABLE, frozenset({"e7"}))
    assert resolver.focused() is not None
