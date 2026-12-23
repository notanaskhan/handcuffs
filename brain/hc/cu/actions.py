"""One computer-use `tool_use` block as a typed, bounds-checked `CuAction` (design note § 1 step 2).

Members are the docs' 17 (`computer_toolset_20260801`, read 2026-12-23,
https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool); extras are our custom tools
(§ 4; this slice ships `launch`). Bounds are ours and tighter than the docs': every point inside the fixed
shot `[0, W) x [0, H)` (refused, never clamped), `repeat` <= 20, `scroll_amount` <= 15, `wait` <= 10 s,
`hold_key` <= 2 s, typed text <= 4,000 characters. A block that fails is `CuParseError` with a fixed message
the model sees as the block's `is_error` text: never the input echoed back.
"""

import math
from dataclasses import dataclass
from typing import Any

from hc.cu import keys

TOOLSET = "computer"
CLICKS = frozenset({"left_click", "right_click", "middle_click", "double_click", "triple_click"})
POINTER = CLICKS | {"mouse_move", "left_click_drag", "left_mouse_down", "left_mouse_up", "scroll"}
HELD_BUTTON = frozenset({"left_mouse_down", "left_mouse_up"})
READS = frozenset({"screenshot", "zoom", "cursor_position", "wait"})  # post nothing
MEMBERS = POINTER | READS | {"type", "key", "hold_key"}
EXTRAS = frozenset({"launch"})
TEXT_MAX, REPEAT_MAX, SCROLL_MAX, WAIT_MAX_S, HOLD_MAX_S, APP_MAX = 4000, 20, 15, 10.0, 2.0, 128
DIRECTIONS = frozenset({"up", "down", "left", "right"})


class CuParseError(ValueError):
    """A block we won't run; `str()` is fixed text for the model."""


@dataclass(frozen=True, slots=True)
class CuAction:
    tool_id: str
    name: str  # a toolset member or an extra
    extra: bool = False
    point: tuple[int, int] | None = None  # shot pixels
    to: tuple[int, int] | None = None  # left_click_drag's end
    text: str | None = None  # type text, launch app name
    combos: tuple[str, ...] = ()  # key / hold_key, our grammar
    mods: tuple[str, ...] = ()  # click / scroll modifiers
    direction: str | None = None
    amount: int | None = None
    repeat: int = 1
    duration_s: float | None = None  # wait / hold_key
    region: tuple[int, int, int, int] | None = None  # zoom

    @property
    def posts(self) -> bool:
        """Whether running it posts input (or opens an app)."""
        return self.name not in READS


def _fail(text: str) -> CuParseError:
    return CuParseError(text)


def _point(value: Any, width: int, height: int, field: str) -> tuple[int, int]:
    if (not isinstance(value, list) or len(value) != 2
            or not all(type(v) is int for v in value)):  # fmt: skip
        raise _fail(f"Error: {field} must be [x, y] integers in screenshot pixels.")
    x, y = value
    if not (0 <= x < width and 0 <= y < height):
        raise _fail(f"Error: {field} is outside the screenshot ({width}x{height}); nothing was done.")
    return x, y


def _seconds(value: Any, limit: float, field: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise _fail(f"Error: {field} must be a number of seconds.")
    if value > limit:
        raise _fail(f"Error: {field} may be at most {limit:g} seconds here.")
    return float(value)


def parse(block: dict[str, Any], width: int, height: int) -> CuAction:
    """The typed action for one tool_use block, or CuParseError."""
    tool_id, name = block.get("id"), block.get("name")
    data = block.get("input")
    if type(tool_id) is not str or type(name) is not str or not isinstance(data, dict):
        raise _fail("Error: malformed tool call.")
    extra = block.get("toolset_name") != TOOLSET
    if extra:
        if name not in EXTRAS:
            raise _fail("Error: unknown tool.")
        return _launch(tool_id, data)
    if name not in MEMBERS:
        raise _fail("Error: this action isn't supported here.")
    if name in HELD_BUTTON:  # security pass HIGH 2: a button left down across steps; drags use left_click_drag
        raise _fail("Error: left_mouse_down/left_mouse_up aren't supported here; use left_click_drag.")
    base: dict[str, Any] = {"tool_id": tool_id, "name": name}
    if name in CLICKS | {"scroll"}:
        mods = keys.modifiers(data.get("text"))
        if mods is None:
            raise _fail("Error: text must name modifiers (shift, ctrl, alt, super).")
        base["mods"] = mods
        if data.get("coordinate") is not None:
            base["point"] = _point(data["coordinate"], width, height, "coordinate")
    if name == "mouse_move":
        base["point"] = _point(data.get("coordinate"), width, height, "coordinate")
    elif name == "left_click_drag":
        base["point"] = _point(data.get("start_coordinate"), width, height, "start_coordinate")
        base["to"] = _point(data.get("coordinate"), width, height, "coordinate")
        mods = keys.modifiers(data.get("text"))
        if mods is None:
            raise _fail("Error: text must name modifiers (shift, ctrl, alt, super).")
        base["mods"] = mods
    elif name == "scroll":
        direction, amount = data.get("scroll_direction"), data.get("scroll_amount")
        if direction not in DIRECTIONS:
            raise _fail("Error: scroll_direction must be up, down, left or right.")
        if type(amount) is not int or not 1 <= amount <= SCROLL_MAX:
            raise _fail(f"Error: scroll_amount must be 1 to {SCROLL_MAX}.")
        base["direction"], base["amount"] = direction, amount
    elif name == "type":
        text = data.get("text")
        if type(text) is not str or not text:
            raise _fail("Error: text is required.")
        if len(text) > TEXT_MAX:
            raise _fail(f"Error: type at most {TEXT_MAX} characters per call.")
        base["text"] = text
    elif name in ("key", "hold_key"):
        raw = data.get("text")
        combos = (keys.sequence(raw) if isinstance(raw, str) else None) if name == "key" else _one(raw)
        if combos is None:
            raise _fail("Error: that key isn't supported; use names like Return, Tab, ctrl+l, super+t.")
        base["combos"] = combos
        if name == "key":
            repeat = data.get("repeat", 1)
            if type(repeat) is not int or not 1 <= repeat <= REPEAT_MAX:
                raise _fail(f"Error: repeat must be 1 to {REPEAT_MAX}.")
            base["repeat"] = repeat
        else:
            base["duration_s"] = _seconds(data.get("duration"), HOLD_MAX_S, "duration")
    elif name == "wait":
        base["duration_s"] = _seconds(data.get("duration", 1), WAIT_MAX_S, "duration")
    elif name == "zoom":
        base["region"] = _region(data.get("region"), width, height)
    return CuAction(**base)


def _one(text: Any) -> tuple[str, ...] | None:
    got = keys.combo(text) if isinstance(text, str) else None
    return (got,) if got is not None else None


def _region(value: Any, width: int, height: int) -> tuple[int, int, int, int]:
    if not isinstance(value, list) or len(value) != 4 or not all(type(v) is int for v in value):
        raise _fail("Error: region must be [x0, y0, x1, y1] integers.")
    x0, y0, x1, y1 = value
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise _fail(f"Error: region must lie inside the screenshot ({width}x{height}) with x0<x1, y0<y1.")
    return x0, y0, x1, y1


def _launch(tool_id: str, data: dict[str, Any]) -> CuAction:
    app = data.get("app")
    if type(app) is not str or not app.strip() or len(app) > APP_MAX:
        raise _fail("Error: app must name an application.")
    return CuAction(tool_id=tool_id, name="launch", extra=True, text=app.strip())
