"""The wire `input` body safety derives for a computer-use decision (vision-core, protocol v1.15; ADR 0073).

A computer-use action reaches the gate as an ordinary `Action` (verb by effect: a click is a `tap`, typing a
`put`, a key a `keys`, a scroll or a hover a `scroll`, `launch` a `launch`) whose `args` carry the member
(`cu`) and its shot coordinates, so the decision's digest binds them. Its resolver is a `CuStep` view: the hit
facts at the point (or the focus) as the one target `e1`. At decide time `remember` asks `input_body` for the
body a ticket may carry. It is built here from the Action and the step, never from caller wire args, and only
when they agree: the member maps to the verb the gate judged, the point is the one in the Action's args, typed
text and key combos are exactly what the stages read, and `launch` carries the one bundle id hard-deny
resolved. Anything else: no body, so no `input` ticket can be minted.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from hc.core.action import Action, Verb
from hc.core.browsers import is_browser
from hc.safety.hard_deny import launch_target

FINGERPRINT = re.compile(r"fp_[0-9a-f]{16}")
SHOT = re.compile(r"shot_[0-9a-f]{8,32}")
TAPS = frozenset({"left_click", "right_click", "middle_click", "double_click", "triple_click",
                  "left_click_drag", "left_mouse_down", "left_mouse_up"})  # fmt: skip
VERB_OF = {**dict.fromkeys(TAPS, Verb.TAP), "mouse_move": Verb.SCROLL, "scroll": Verb.SCROLL,
           "type": Verb.PUT, "paste": Verb.PUT, "key": Verb.KEYS, "hold_key": Verb.KEYS,
           "launch": Verb.LAUNCH, "open_url": Verb.LAUNCH, "spotlight": Verb.KEYS, "space_left": Verb.KEYS,
           "space_right": Verb.KEYS, "media": Verb.KEYS, "window": Verb.LAUNCH}  # fmt: skip
# ADR 0076: the one chord each of these extras posts (the client posts exactly these at the HID tap)
CHORD_OF = {"spotlight": "cmd+space", "space_left": "ctrl+left", "space_right": "ctrl+right"}
OPENS = frozenset(
    {"launch", "open_url", "window"}
)  # the app is the one hard-deny resolved, not the front app
# ADR 0078: the F-key chord the gate judged for each media key, and the window moves (closed sets)
MEDIA_CHORD = {"previous": "f7", "play_pause": "f8", "next": "f9", "mute": "f10", "volume_down": "f11",
               "volume_up": "f12"}  # fmt: skip
WINDOW_MOVES = frozenset({"full_screen", "exit_full_screen", "minimize", "minimize_all", "tile_left",
                          "tile_right", "other_display"})  # fmt: skip
ARG_KEYS = ("point", "to", "text", "direction", "amount", "repeat", "duration_ms", "mods")


@dataclass(frozen=True, slots=True)
class CuStep:
    """One computer-use step as the gate's resolver sees it: the shot, the member, its wire args and the
    fingerprint of the element the client hit-tested (None: nothing readable there)."""

    shot_id: str
    member: str
    args: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    fingerprint: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "args", MappingProxyType(dict(self.args)))


def _point(value: Any) -> tuple[int, int] | None:
    if isinstance(value, Mapping) and set(value) == {"x", "y"}:
        x, y = value["x"], value["y"]
        if type(x) is int and type(y) is int:
            return x, y
    return None


def _agrees(step: CuStep, action: Action) -> bool:
    a = action.args
    if a.get("cu") != step.member or VERB_OF.get(step.member) is not action.verb:
        return False
    point = _point(step.args.get("point"))
    if (a.get("x"), a.get("y")) != ((point[0], point[1]) if point else (None, None)):
        return False
    to = _point(step.args.get("to"))
    if (a.get("x2"), a.get("y2")) != ((to[0], to[1]) if to else (None, None)):
        return False
    if step.args.get("mods") != a.get("mods") or step.args.get("repeat") != a.get("repeat"):
        return False  # ADR 0076 (M6): modifiers and repeat counts are what the gate judged
    if step.member in ("type", "paste"):
        return step.args.get("text") == a.get("text")
    if step.member in ("key", "hold_key"):
        return step.args.get("text") == a.get("combo")
    if step.member in CHORD_OF:
        if a.get("combo") != CHORD_OF[step.member]:
            return False
        return step.args.get("text") == a.get("query") if step.member == "spotlight" else (
            step.args.get("text") is None)  # fmt: skip
    if step.member == "open_url":
        return type(a.get("url")) is str and step.args.get("text") == a.get("url")
    text = step.args.get("text")
    if step.member == "media":  # ADR 0078: the one system key the gate judged as its F-key chord
        return type(text) is str and text in MEDIA_CHORD and a.get("media") == text and (
            a.get("combo") == MEDIA_CHORD[text])  # fmt: skip
    if step.member == "window":
        return type(text) is str and text in WINDOW_MOVES and a.get("window") == text
    return step.member == "launch" or step.args.get("text") is None


def input_body(decision: Any, action: Action, ctx: Any) -> dict[str, Any] | None:
    """The `input` body (before the Live binding), or None."""
    step = getattr(ctx.resolver, "cu_step", None)
    if type(step) is not CuStep or not SHOT.fullmatch(step.shot_id) or not _agrees(step, action):
        return None
    if step.fingerprint is not None and not FINGERPRINT.fullmatch(step.fingerprint):
        return None
    args = {k: step.args.get(k) for k in ARG_KEYS}
    if set(step.args) - set(ARG_KEYS):
        return None
    if step.member in OPENS:
        bundle, _ = launch_target(action, ctx)
        if bundle is None or (step.member == "open_url" and not is_browser(bundle)):
            return None  # ADR 0076: a URL opens only in a known browser the gate resolved
        app: dict[str, Any] = {"bundle_id": bundle, "pid": None}
        if step.member == "launch":
            args["text"] = bundle
    elif type(action.app.pid) is not int:
        return None
    else:
        app = {"bundle_id": action.app.bundle_id, "pid": action.app.pid}
    for key in ("point", "to"):
        point = _point(args[key])
        args[key] = {"x": point[0], "y": point[1]} if point else None
    return {"action_id": str(decision.action_id), "decision_id": decision.decision_id,
            "shot_id": step.shot_id,
            "member": step.member, "args": args, "app": app, "fingerprint": step.fingerprint}  # fmt: skip
