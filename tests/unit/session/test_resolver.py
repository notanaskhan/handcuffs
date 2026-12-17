"""F030 Rev 2 items 1 and 3: the shown-view resolver (trimmed rows, table_gen, fingerprint, stale focus)."""

import pytest

from hc.core.action import Verb
from hc.observe.table import ElementTable, Row
from hc.safety.intent import TargetInfo
from hc.session.resolver import ShownResolver, moves_focus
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
    assert moves_focus(action(verb, "e1" if verb is not Verb.LAUNCH else None))


@pytest.mark.parametrize("combo", ["cmd+a", "a", "delete", "space", "return", "cmd+c"])
def test_other_keys_keep_focus(combo: str) -> None:
    resolver = loaded()
    resolver.after(action(Verb.KEYS, combo=combo))
    assert resolver.focused() is not None


def test_a_new_turn_clears_the_stale_mark() -> None:
    resolver = loaded()
    resolver.after(action(Verb.KEYS, combo="tab"))
    resolver.load(TABLE, frozenset({"e7"}))
    assert resolver.focused() is not None
