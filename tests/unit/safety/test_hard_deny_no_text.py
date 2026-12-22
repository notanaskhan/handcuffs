"""chrome-focus (ADR 0065): hard-deny's secure-field rule for shortcuts that insert no text, when the resolver
answered and reported no focused element (Chrome reports none while another app is frontmost)."""

import pytest

import hc.safety.hard_deny as hd
from hc.core.action import Verb
from hc.safety.gate import Outcome
from hc.safety.intent import MODIFIERS
from unit.safety.test_hard_deny import ALLOW, SECRET, Stub, act, ctx, deny, run

# chrome-focus (ADR 0065): browser/window shortcuts that insert no text and move no secret pass hard-deny when
# no focus is reported (Chrome in the background reports none). A known secure focus still denies them, and a
# resolver error stays unknown (fail closed).
NO_TEXT = ["cmd+l", "cmd+t", "cmd+n", "cmd+w", "cmd+r", "cmd+f", "cmd+g", "cmd+1", "cmd+9", "cmd+shift+t",
           "cmd+shift+n", "cmd+shift+w", "cmd+shift+r", "cmd+left", "cmd+right", "ctrl+tab", "ctrl+shift+tab",
           "Command+L", "shift+cmd+T"]  # fmt: skip
STILL_UNKNOWN = ["a", "shift+a", "space", "return", "enter", "cmd+return", "cmd+shift+return", "ctrl+return",
                 "cmd+v", "cmd+shift+v", "cmd+alt+shift+v", "cmd+c", "cmd+x", "cmd+a", "cmd+z", "cmd+shift+z",
                 "cmd+d", "cmd+q", "cmd+b", "cmd+0", "cmd+alt+l", "cmd+ctrl+l", "cmd+fn+l", "ctrl+l",
                 "ctrl+y", "ctrl+t", "ctrl+o", "ctrl+d", "ctrl+k", "alt+tab", "cmd+tab", "ctrl+alt+tab",
                 "cmd+delete", "cmd+forwarddelete", "cmd+space", "cmd+l+t", "cmd+escape", "delete",
                 "cmd+up", "cmd+down", "cmd+f1", "cmd"]  # fmt: skip


@pytest.mark.parametrize("combo", NO_TEXT)
def test_no_text_shortcuts_pass_with_no_reported_focus(combo: str) -> None:
    nothing = ctx(resolver=Stub(focus=None))
    assert run(act(Verb.KEYS, target=None, combo=combo), nothing) == ALLOW


@pytest.mark.parametrize("combo", NO_TEXT)
def test_no_text_shortcuts_still_deny_on_a_secure_focus_or_a_broken_resolver(combo: str) -> None:
    keys = act(Verb.KEYS, target=None, combo=combo)
    assert run(keys, ctx(resolver=Stub(focus=SECRET))) == deny(hd.SECURE, "secure-target")
    for broken in (Stub(broken=True), Stub(focus="garbage")):
        assert run(keys, ctx(resolver=broken)) == deny(hd.SECURE, "secure-unknown")


@pytest.mark.parametrize("combo", STILL_UNKNOWN)
def test_typing_pasting_and_submitting_keys_stay_denied_with_no_reported_focus(combo: str) -> None:
    nothing = ctx(resolver=Stub(focus=None))
    got = run(act(Verb.KEYS, target=None, combo=combo), nothing)
    assert got[0] is Outcome.DENY and got[1][0] in (hd.SECURE, hd.UNPARSEABLE_KEYS), (combo, got)


def test_the_no_text_set_holds_cmd_or_is_ctrl_tab_and_never_a_typing_key() -> None:
    for keys in hd.NO_TEXT_SHORTCUTS:
        main = keys - MODIFIERS
        assert len(main) == 1 and keys & MODIFIERS, keys
        assert keys <= {"cmd", "shift", *main} or keys <= {"ctrl", "shift", "tab"}, keys
        assert "cmd" in keys or main == {"tab"}, keys
        assert not main & {"v", "c", "x", "a", "z", "d", "q", "return", "space", "delete", "forwarddelete"}
