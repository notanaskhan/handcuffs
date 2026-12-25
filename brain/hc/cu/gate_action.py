"""A computer-use step as the gate's `Action` and its `CuStep` (design note § 3): the verb by effect, the
   member and its shot coordinates in `args` (so the decision's digest binds them), the hit target as `e1`.

| member | verb | target |
|---|---|---|
| left/right/middle/double/triple_click, left_mouse_down/up, left_click_drag | tap | the hit at the point |
| mouse_move, scroll | scroll | the hit at the point |
| type, paste (extra) | put (at the selection) | the focused element |
| key, hold_key | keys (one combo per step) | none; the gate reads the focus |
| spotlight, space_left/right | keys cmd+space / ctrl+left / ctrl+right | none; the gate reads the focus |
| launch, open_url (extras) | launch (open_url: the browser, plus `url`) | none; hard-deny resolves the app |
| media (extra, ADR 0078) | keys f7-f12 (the Apple media row), plus `media` | none; the gate reads the focus |
| window (extra, ADR 0078) | launch of the app (none named: the front app), plus `window` | none; as launch |

ADR 0076 (M6): click and scroll modifiers (`mods`) and a key's `repeat` are Action args too, so the decision's
digest binds them and `hc.safety.cu_body` refuses a body that differs.

The runtime mints every id (turn, action); nothing from the model becomes one.
"""

from typing import Any

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.cu.actions import CuAction
from hc.cu.view import REF
from hc.safety.cu_body import VERB_OF, CuStep


def _xy(point: tuple[int, int] | None) -> dict[str, int] | None:
    return None if point is None else {"x": point[0], "y": point[1]}


def _ms(seconds: float | None) -> int | None:
    return None if seconds is None else int(seconds * 1000)


def wire_args(cu: CuAction, combo: str | None) -> dict[str, Any]:
    """The `input` args for one step (closed, all keys present)."""
    text = combo if cu.name in ("key", "hold_key") else cu.url if cu.name == "open_url" else cu.text
    if cu.name in ("media", "window"):
        text = cu.control
    return {
        "point": _xy(cu.point), "to": _xy(cu.to), "text": text, "direction": cu.direction,
        "amount": cu.amount, "repeat": cu.repeat if cu.name == "key" else None,
        "duration_ms": _ms(cu.duration_s) if cu.name == "hold_key" else None,
        "mods": "+".join(cu.mods) if cu.mods else None, "files": None,
        "integration": None, "map": None,
    }  # fmt: skip


def build(cu: CuAction, *, combo: str | None, shot_id: str, fingerprint: str | None, agent: AgentRef,
          app: AppRef, turn: TurnId, line_no: int, targeted: bool,
          front: str | None = None) -> tuple[Action, CuStep]:  # fmt: skip
    """`front`: the front app's bundle id, the browser an `open_url` with no `app` opens in (and the app a
    `window` with no `app` arranges)."""
    verb = VERB_OF[cu.name]
    args: dict[str, str | int] = {"cu": cu.name}
    if cu.point is not None:
        args["x"], args["y"] = cu.point
    if cu.to is not None:
        args["x2"], args["y2"] = cu.to
    if verb is Verb.PUT:
        args["text"], args["at"] = cu.text or "", "selection"
    elif verb is Verb.KEYS:
        args["combo"] = combo or ""
        if cu.name == "spotlight":
            args["query"] = cu.text or ""
        if cu.name == "media":
            args["media"] = cu.control or ""
    elif verb is Verb.LAUNCH:
        own = cu.name in ("open_url", "window") and cu.text is None
        args["app"] = (front or "") if own else cu.text or ""
        if cu.url is not None:
            args["url"] = cu.url
        if cu.name == "window":
            args["window"] = cu.control or ""
    elif cu.name == "scroll":
        args["direction"], args["amount"] = cu.direction or "down", cu.amount or 1
    if cu.mods:
        args["mods"] = "+".join(cu.mods)
    if cu.name == "key":
        args["repeat"] = cu.repeat
    target = REF if targeted and verb in (Verb.TAP, Verb.PUT, Verb.SCROLL) else None
    action = Action(id=ActionId.new(), agent=agent, app=app, verb=verb, args=args, target=target, turn=turn,
                    line_no=line_no)  # fmt: skip
    step = CuStep(shot_id=shot_id, member=cu.name, args=wire_args(cu, combo), fingerprint=fingerprint)
    return action, step
