"""F194 (contract D1, Rev 1 items 2, 4, 5): which keys re-bind, and the one focused row of a fresh look."""

from typing import Any

import pytest

from hc.core.action import Verb
from hc.observe.table import ElementTable, Row
from hc.safety.intent import TargetInfo
from hc.session import fresh_focus
from hc.session.resolver import ShownResolver, merge_looks
from unit.safety.search_support import CHROME_LABEL
from unit.session.run_support import action, element, observation

BUNDLE, PID, GEN = "com.google.Chrome", 42, 41
BAR, WEB = "fp_00000000000000e3", "fp_00000000000000e9"
FOCUSED = ("enabled", "editable", "focused")


def bar(**kw: Any) -> dict[str, Any]:
    base = element("e3", "AXTextField", CHROME_LABEL, flags=("enabled", "editable"), fp=BAR, value="")
    base.update(kw)
    return base


def web(**kw: Any) -> dict[str, Any]:
    base = element("e9", "AXWebArea", "Page", flags=("enabled", "focused"), fp=WEB, in_web=True)
    base.update(kw)
    return base


TURN = [bar(), web()]
SHOWN = ElementTable.from_observation(observation(elements=TURN).body).rows


def body(elements: list[dict[str, Any]] | None = None, **kw: Any) -> Any:
    app = {"bundle_id": BUNDLE, "name": "Google Chrome", "pid": PID}
    got = observation(
        elements=elements
        if elements is not None
        else [bar(flags=FOCUSED, value="youtube.com"), web(flags=("enabled",))],
        app=app,
    ).body
    return got.model_copy(update={"gen": GEN + 1, **kw})


def pick(b: Any, shown: tuple[Row, ...] = SHOWN, **kw: Any) -> Row | None:
    args: dict[str, Any] = {"bundle": BUNDLE, "pid": PID, "gen": GEN, "shown": shown}
    args.update(kw)
    return fresh_focus.pick(b, **args)


def test_picks_the_fresh_address_bar_under_its_shown_ref() -> None:
    row = pick(body())
    assert row is not None and row.ref == "e3" and row.fingerprint == BAR
    assert row.value == "youtube.com"  # the fresh look's value (M8), never the turn's ""
    assert row.label == CHROME_LABEL and row.container == "none" and row.window_default_button is False


def _two_focused() -> Any:
    return body([bar(flags=FOCUSED), web()])


def _app(**kw: Any) -> Any:
    b = body()
    return b.model_copy(update={"app": b.app.model_copy(update=kw)})


REJECTS: dict[str, Any] = {
    "two-focused": lambda: pick(_two_focused()),
    "none-focused": lambda: pick(body([bar(), web(flags=("enabled",))])),
    "trimmed": lambda: pick(body(), shown=tuple(r for r in SHOWN if r.ref != "e3")),
    "twin-shown": lambda: pick(
        body(),
        shown=(
            *SHOWN,
            Row("e4", "AXTextField", CHROME_LABEL, fingerprint=BAR, container="none", in_web=False),
        ),
    ),
    "twin-in-fresh": lambda: pick(body([bar(flags=FOCUSED), bar(ref="e4"), web(flags=("enabled",))])),
    "off-space": lambda: pick(body(reach="off_space")),
    "other-pid": lambda: pick(_app(pid=43)),
    "other-bundle": lambda: pick(_app(bundle_id="com.apple.Safari")),
    "gen-equal": lambda: pick(body(gen=GEN)),
    "gen-older": lambda: pick(body(gen=GEN - 1)),
    "pid-unknown": lambda: pick(body(), pid=None),
    "none": lambda: pick(None),
    "not-a-body": lambda: pick({"elements": []}),
    "role-changed": lambda: pick(body([bar(flags=FOCUSED, role="AXComboBox"), web(flags=("enabled",))])),
    "subrole-changed": lambda: pick(
        body([bar(flags=FOCUSED, subrole="AXSearchField"), web(flags=("enabled",))])
    ),
    "in-web-changed": lambda: pick(body([bar(flags=FOCUSED, in_web=True), web(flags=("enabled",))])),
    "container-changed": lambda: pick(body([bar(flags=FOCUSED, container="sheet"), web(flags=("enabled",))])),
}


@pytest.mark.parametrize("case", sorted(REJECTS))
def test_pick_rejects(case: str) -> None:
    assert REJECTS[case]() is None


def test_facts_combined_fail_closed() -> None:
    shown = Row(
        "e3",
        "AXTextField",
        "A",
        "",
        fingerprint=BAR,
        container="none",
        in_web=False,
        window_default_button=None,
    )
    fresh = Row(
        "e5",
        "AXTextField",
        "B",
        "v",
        fingerprint=BAR,
        container="none",
        in_web=False,
        window_default_button=False,
    )
    got = merge_looks(shown, fresh)
    assert got is not None and got.ref == "e3" and got.label == "B" and got.value == "v"
    assert got.window_default_button is True  # either look not False: True (M20)
    both_false = merge_looks(
        Row(
            "e3", "AXTextField", fingerprint=BAR, container="none", in_web=False, window_default_button=False
        ),
        Row(
            "e3", "AXTextField", fingerprint=BAR, container="none", in_web=False, window_default_button=False
        ),
    )
    assert both_false is not None and both_false.window_default_button is False
    modal = merge_looks(
        Row("e3", "AXTextField", fingerprint=BAR, container="sheet"),
        Row("e3", "AXTextField", fingerprint=BAR, container="sheet"),
    )
    assert modal is not None and modal.container == "sheet"


def _info(row: Row) -> TargetInfo | None:
    resolver = ShownResolver()
    resolver.load(ElementTable(GEN, "Chrome", None, True, "ok", "ax_rich", (row,)), frozenset({row.ref}))
    resolver.after(action(Verb.TAP, row.ref))
    keys = action(Verb.KEYS, combo="return")
    resolver.rebind_keys_focus(keys, row, modal=False, consent=False)
    return resolver.focused()


SECURE_LOOKS = {
    "fresh-secure": (
        Row("e3", "AXTextField", fingerprint=BAR, container="none"),
        Row("e3", "AXTextField", fingerprint=BAR, container="none", secure=True),
    ),
    "shown-secure": (
        Row("e3", "AXTextField", fingerprint=BAR, container="none", secure=True),
        Row("e3", "AXTextField", fingerprint=BAR, container="none"),
    ),
    "secure-role": (
        Row("e3", "AXSecureTextField", fingerprint=BAR, container="none"),
        Row("e3", "AXSecureTextField", fingerprint=BAR, container="none"),
    ),
    "secure-subrole": (
        Row("e3", "AXTextField", fingerprint=BAR, container="none", subrole="AXSecureTextField"),
        Row("e3", "AXTextField", fingerprint=BAR, container="none", subrole="AXSecureTextField"),
    ),
}


@pytest.mark.parametrize("case", sorted(SECURE_LOOKS))
def test_secure_from_either_look(case: str) -> None:
    shown, fresh = SECURE_LOOKS[case]
    merged = merge_looks(shown, fresh)
    assert merged is not None and merged.secure is True
    info = _info(merged)
    assert info is not None and info.secure is True and info.value is None


REBINDS = {
    "return": True,
    "enter": True,
    "Return": True,
    "cmd+l": True,
    "cmd+t": True,
    "ctrl+a": True,
    "cmd+shift+d": True,
    "cmd+return": True,
    "a": False,
    "y": False,
    "space": False,
    "delete": False,
    "backspace": False,
    "forwarddelete": False,
    "del": False,
    "cmd+delete": False,
    "ctrl+delete": False,
    "cmd+space": False,
    # Security review LOW-1: paste, cut and undo edit text the gate never sees, so they stay stale.
    "cmd+v": False,
    "cmd+shift+v": False,
    "cmd+alt+shift+v": False,
    "cmd+x": False,
    "cmd+z": False,
    "cmd+shift+z": False,
    "ctrl+v": False,
    "tab": False,
    "shift+return": False,
    "alt+return": False,
    "escape": False,
    "cmd": False,
    "cmd+bogus": False,
    "": False,
}


@pytest.mark.parametrize("combo", sorted(REBINDS))
def test_rebinds(combo: str) -> None:
    assert fresh_focus.rebinds(action(Verb.KEYS, combo=combo)) is REBINDS[combo]


def test_rebinds_only_keys() -> None:
    assert not fresh_focus.rebinds(action(Verb.TAP, "e3"))
    assert not fresh_focus.rebinds(action(Verb.PUT, "e3", text="return", at="end"))
    assert not fresh_focus.rebinds(None)


def test_fresh_flags_read_the_whole_fresh_table() -> None:
    assert fresh_focus.fresh_flags(body()) == (False, False)
    sheet = body(
        [bar(flags=FOCUSED), web(flags=("enabled",)), element("e20", "AXButton", "OK", container="sheet")]
    )
    assert fresh_focus.fresh_flags(sheet)[0] is True
    cue = body(
        [
            bar(flags=FOCUSED),
            web(flags=("enabled",)),
            element("e21", "AXStaticText", "Notes wants to access your contacts"),
        ]
    )
    assert fresh_focus.fresh_flags(cue)[1] is True
