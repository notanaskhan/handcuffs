"""vision-core: tool_use blocks -> CuAction (bounds, refusals) and xdotool key names -> our combo grammar."""

import pytest

from hc.cu import keys
from hc.cu.actions import parse
from hc.cu.errors import CuParseError

W, H = 1280, 831


def block(name: str, toolset: str | None = "computer", **data: object) -> dict[str, object]:
    out: dict[str, object] = {"id": "toolu_1", "name": name, "input": data}
    if toolset is not None:
        out["toolset_name"] = toolset
    return out


@pytest.mark.parametrize(("text", "want"), [
    ("Return", "return"), ("ctrl+s", "ctrl+s"), ("super+shift+t", "cmd+shift+t"), ("cmd+l", "cmd+l"),
    ("Escape", "escape"), ("BackSpace", "delete"), ("Delete", "forwarddelete"), ("Page_Down", "pagedown"),
    ("A", "shift+a"), ("alt+Left", "alt+left"), ("F5", "f5"), ("space", "space"),
])  # fmt: skip
def test_key_names_map(text: str, want: str) -> None:
    assert keys.combo(text) == want


@pytest.mark.parametrize("text", ["", "ctrl+", "hyper+a", "ctrl+ctrl+a", "slash", "ctrl+é", "a" * 70])
def test_unknown_keys_are_refused(text: str) -> None:
    assert keys.combo(text) is None


def test_key_sequences_and_modifiers() -> None:
    assert keys.sequence("ctrl+a Delete") == ("ctrl+a", "forwarddelete")
    assert keys.sequence("ctrl+a nope") is None
    assert keys.modifiers("shift+ctrl") == ("ctrl", "shift") and keys.modifiers(None) == ()
    assert keys.modifiers("shift+q") is None


def test_click_points_inside_the_shot_only() -> None:
    assert parse(block("left_click", coordinate=[W - 1, H - 1]), W, H).point == (W - 1, H - 1)
    for bad in ([W, 0], [0, H], [-1, 0], [1.5, 2], [1], "1,2"):
        with pytest.raises(CuParseError):
            parse(block("left_click", coordinate=bad), W, H)


@pytest.mark.parametrize(("name", "data"), [
    ("scroll", {"scroll_direction": "down", "scroll_amount": 16}),
    ("scroll", {"scroll_direction": "diagonal", "scroll_amount": 1}),
    ("key", {"text": "Return", "repeat": 21}),
    ("wait", {"duration": 11}),
    ("hold_key", {"text": "shift", "duration": 3}),
    ("type", {"text": "x" * 4001}),
    ("zoom", {"region": [10, 10, 5, 20]}),
    ("left_click_drag", {"start_coordinate": [0, 0], "coordinate": [W, 0]}),
    ("left_click", {"coordinate": [1, 1], "text": "hyper"}),
    ("teleport", {}),
])  # fmt: skip
def test_bounds(name: str, data: dict[str, object]) -> None:
    with pytest.raises(CuParseError):
        parse(block(name, **data), W, H)


def test_errors_never_echo_input() -> None:
    with pytest.raises(CuParseError) as info:
        parse(block("type", text="SECRET" * 1000), W, H)
    assert "SECRET" not in str(info.value)


def test_extras_need_their_own_names() -> None:
    got = parse(block("launch", toolset=None, app=" Safari "), W, H)
    assert got.extra and got.text == "Safari"
    with pytest.raises(CuParseError):
        parse(block("bash", toolset=None, command="ls"), W, H)
    with pytest.raises(CuParseError):
        parse(block("launch", toolset="computer", app="Safari"), W, H)


def test_reads_post_nothing() -> None:
    assert not parse(block("screenshot"), W, H).posts
    assert not parse(block("wait", duration=1), W, H).posts
    assert parse(block("mouse_move", coordinate=[1, 1]), W, H).posts
