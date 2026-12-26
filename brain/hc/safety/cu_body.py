"""The wire `input` body safety derives for a computer-use decision (vision-core, protocol v1.15; ADR 0073).

A computer-use action reaches the gate as an ordinary `Action` (verb by effect: a click is a `tap`, typing a
`put`, a key a `keys`, a scroll or a hover a `scroll`, `launch` a `launch`) whose `args` carry the member
(`cu`) and its shot coordinates, so the decision's digest binds them. Its resolver is a `CuStep` view: the hit
facts at the point (or the focus) as the one target `e1`. At decide time `remember` asks `input_body` for the
body a ticket may carry. It is built here from the Action and the step, never from caller wire args, and only
when they agree: the member maps to the verb the gate judged, the point is the one in the Action's args, typed
text and key combos are exactly what the stages read, and `launch` carries the one bundle id hard-deny
resolved. Anything else: no body, so no `input` ticket can be minted.

file-tools (ADR 0079): a `files` step is a `file` Action whose args carry the operation, the paths, and the
facts the read-only stat step reported (count, overwrite, runnable); its body's `files` args are rebuilt from
those Action args (`file_args`) and must equal the step's, and its app is Finder with no pid.

integrations (ADR 0085): an `integration` step's body `integration` args are rebuilt from its Action
(hc.safety.integration_body) and must equal the step's; its app is `integration.<capability>` with no pid.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from hc.core.action import Action, Verb
from hc.core.browsers import is_browser
from hc.safety.hard_deny import launch_target
from hc.safety.integration_body import integration_args, wire_app
from hc.safety.map_body import wire_map

FINGERPRINT = re.compile(r"fp_[0-9a-f]{16}")
SHOT = re.compile(r"shot_[0-9a-f]{8,32}")
TAPS = frozenset({"left_click", "right_click", "middle_click", "double_click", "triple_click",
                  "left_click_drag", "left_mouse_down", "left_mouse_up"})  # fmt: skip
VERB_OF = {**dict.fromkeys(TAPS, Verb.TAP), "mouse_move": Verb.SCROLL, "scroll": Verb.SCROLL,
           "type": Verb.PUT, "paste": Verb.PUT, "key": Verb.KEYS, "hold_key": Verb.KEYS,
           "launch": Verb.LAUNCH, "open_url": Verb.LAUNCH, "spotlight": Verb.KEYS, "space_left": Verb.KEYS,
           "space_right": Verb.KEYS, "media": Verb.KEYS, "window": Verb.LAUNCH,
           "files": Verb.FILE, "integration": Verb.INTEGRATION}  # fmt: skip
# ADR 0076: the one chord each of these extras posts (the client posts exactly these at the HID tap)
CHORD_OF = {"spotlight": "cmd+space", "space_left": "ctrl+left", "space_right": "ctrl+right"}
OPENS = frozenset({"launch", "open_url", "window"})  # the app hard-deny resolved, not the front app
# ADR 0078: the F-key chord the gate judged for each media key, and the window moves (closed sets)
MEDIA_CHORD = {"previous": "f7", "play_pause": "f8", "next": "f9", "mute": "f10", "volume_down": "f11",
               "volume_up": "f12"}  # fmt: skip
WINDOW_MOVES = frozenset({"full_screen", "exit_full_screen", "minimize", "minimize_all", "tile_left",
                          "tile_right", "other_display"})  # fmt: skip
ARG_KEYS = (
    "point",
    "to",
    "text",
    "direction",
    "amount",
    "repeat",
    "duration_ms",
    "mods",
    "files",
    "integration",
    "map",
)
FINDER = "com.apple.finder"  # ADR 0079: a `files` step's wire app (the client does the work; no pid)
_FILE_FIELDS = ("op", "paths", "dest", "name", "window", "judged")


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


def _map_agrees(step: CuStep, action: Action) -> bool:
    """v1.25: a map action's body agrees with the Action the gate judged: the same element, version, kind,
    expected effect and element facts, the typed text or key combo, and nothing else."""
    a = action.args
    if step.args.get("map") != wire_map(action) or step.args.get("map") is None:
        return False
    if any(step.args.get(k) is not None for k in ARG_KEYS if k not in ("map", "text")):
        return False
    text = step.args.get("text")
    kind = a.get("kind")
    if kind in ("type", "append"):  # v1.32 append: the text typed after what the field holds
        return type(text) is str and text == a.get("text")
    if kind == "key":
        return type(text) is str and text == a.get("combo")
    if kind == "choose":  # v1.28: the value is the item (or, into a field, the text) the gate judged
        return type(text) is str and text == (a.get("text") if action.verb is Verb.PUT else a.get("item"))
    if kind == "set":
        return text in ("on", "off") and text == a.get("state")
    if kind == "slide":  # v1.29: the value the gate judged
        return type(text) is str and text == a.get("value")
    return text is None


def _agrees(step: CuStep, action: Action) -> bool:
    a = action.args
    if step.member == "map_act" or a.get("cu") == "map_act":
        return step.member == "map_act" and a.get("cu") == "map_act" and _map_agrees(step, action)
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
    if step.member == "files":
        return step.args.get("text") is None and step.args.get("files") == file_args(action) and (
            step.args.get("integration") is None and step.args.get("map") is None)  # fmt: skip
    if step.member == "integration":  # ADR 0085
        wire = integration_args(action)
        return wire is not None and step.args.get("integration") == wire and all(
            step.args.get(k) is None for k in ARG_KEYS if k != "integration")  # fmt: skip
    if any(step.args.get(k) is not None for k in ("files", "integration", "map")):
        return False
    text = step.args.get("text")
    if step.member == "media":  # ADR 0078: the one system key the gate judged as its F-key chord
        return type(text) is str and text in MEDIA_CHORD and a.get("media") == text and (
            a.get("combo") == MEDIA_CHORD[text])  # fmt: skip
    if step.member == "window":
        return type(text) is str and text in WINDOW_MOVES and a.get("window") == text
    return step.member == "launch" or step.args.get("text") is None


def file_args(action: Action) -> dict[str, Any] | None:
    """ADR 0079: the wire `files` args a `file` Action stands for, exactly as the gate judged it: the paths
    (one per line), the destination, the new name, the window, and for every change the stat facts the client
    re-checks at post time (`judged`; None for the read-only stat). None when the args don't have that
    shape."""
    a = action.args
    if action.verb is not Verb.FILE or set(a) != FILE_ACTION_KEYS:
        return None
    op, paths = a["op"], a["paths"]
    if type(op) is not str or type(paths) is not str or not paths:
        return None
    strs = [a[k] for k in ("dest", "name", "window", "folder", "summary", "items", "purpose")]
    nums = [a[k] for k in ("count", "overwrite", "runnable")]
    if not all(type(v) is str for v in strs) or not all(type(v) is int for v in nums):
        return None
    count = a["count"]
    if a["overwrite"] not in (0, 1) or a["runnable"] not in (0, 1) or type(count) is not int:
        return None
    if not 0 <= count <= 100:
        return None
    items = _items(a["items"])
    if items is None or (op == "stat" and items):
        return None
    purpose = a["purpose"] or None
    if (op == "stat") != (purpose is not None) or (purpose is not None and purpose not in PURPOSES):
        return None
    judged = None if op == "stat" else {"count": count, "overwrite": a["overwrite"] == 1,
                                        "runnable": a["runnable"] == 1, "items": items}  # fmt: skip
    return {"op": op, "paths": paths.split("\n"), "dest": a["dest"] or None, "name": a["name"] or None,
            "window": a["window"] or None, "judged": judged, "purpose": purpose}  # fmt: skip


# ADR 0079: a `file` Action's args, always all present (empty text / 0 when they don't apply)
FILE_ACTION_KEYS = frozenset({"cu", "op", "purpose", "paths", "dest", "name", "window", "count", "folder",
                              "overwrite", "runnable", "items", "summary"})  # fmt: skip
PURPOSES = frozenset({"open", "move", "rename", "trash"})
_ITEM_KEYS = frozenset({"path", "name", "kind", "inside", "id"})


def _items(text: object) -> list[dict[str, Any]] | None:
    """Security pass 2026-12-24: the stat items the gate judged (canonical JSON text in the Action's args),
    or None when they aren't exactly that shape."""
    if type(text) is not str or len(text) > 200_000:
        return None
    try:
        got = json.loads(text)
    except ValueError:
        return None
    if not isinstance(got, list) or len(got) > 100:
        return None
    for item in got:
        if not isinstance(item, dict) or set(item) != _ITEM_KEYS:
            return None
        if not all(type(item[k]) is str for k in ("path", "name", "kind", "id")):
            return None
        if item["inside"] is not None and type(item["inside"]) is not int:
            return None
    return got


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
    if step.member == "files":
        app: dict[str, Any] = {"bundle_id": FINDER, "pid": None}
    elif step.member == "integration":
        app = wire_app(action)
    elif step.member in OPENS:
        bundle, _ = launch_target(action, ctx)
        if bundle is None or (step.member == "open_url" and not is_browser(bundle)):
            return None  # ADR 0076: a URL opens only in a known browser the gate resolved
        app = {"bundle_id": bundle, "pid": None}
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
