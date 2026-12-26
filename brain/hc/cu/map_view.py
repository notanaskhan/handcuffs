"""Live map actions as the gate sees them (protocol v1.25, docs/engine/plan.md § 3 and § 9: every action goes
through the existing safety gate).

A map action is an ordinary `Action` (a click or a focus is a `tap`, typing a `put`, a key a `keys`) whose
args carry the member (`cu: map_act`), the element id, the map version, the expected effect and the element's
facts (role, label, sensitive), so the decision's digest binds them. Its resolver is a `MapView`: the map
element's real facts as the one target `e1` (and as the focus for typing and keys), so name_floor, the send /
spend / delete rules, hard_deny and the policy table apply unchanged. The view names its member
`map.<kind>` for the policy table. The ticketed `input` body is built by hc.safety.cu_body from the Action
and the step, never from model input.
"""

from dataclasses import dataclass
from typing import Any

from hc.core.action import Action, Verb
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.cu.view import REF, CuView
from hc.safety.cu_body import CuStep
from hc.safety.intent import TargetInfo
from hc.safety.map_body import verb_of
from hc.wire.map import MapElement

NO_SHOT = "shot_00000000"  # a map action names an element, not a shot point (the client ignores it)


@dataclass(frozen=True, slots=True)
class MapView(CuView):
    kind: str = "click"

    def policy_facts(self) -> dict[str, object]:
        return {"member": f"map.{self.kind}", "site": self.site}


def target_info(element: MapElement) -> TargetInfo:
    """The element's facts as the gate's TargetInfo. `near` is the nearest named ancestor's label, as on the
    vision path (the money and send rules read a price beside a final button there). A label the client
    inferred from a child's text doesn't make the target named: it counts as near text. The container is
    unknown (None: treated as modal, so it only over-asks); the element is in web content. v1.31: the subrole
    is the element's own (AXToggle: a toggle button, judged as a button, never as an entry control or a
    consent box; seam review M(c))."""
    label, near = (None, element.label) if element.inferred else (element.label, element.near)
    if element.inferred and element.near:
        near = f"{element.label} {element.near}" if element.label else element.near
    return TargetInfo(role=element.role, label=label, value=None, near=near, secure=element.sensitive,
                      context=None, subrole=element.subrole, in_web=True)  # fmt: skip


def _judged(e: MapElement) -> dict[str, Any]:
    return {"role": e.role, "label": e.label, "near": e.near, "inferred": e.inferred,
            "sensitive": e.sensitive}  # fmt: skip


def build(kind: str, element: MapElement, *, version: int, expected: str, text: str | None, agent: AgentRef,
          app: AppRef, turn: TurnId, line_no: int, shot_id: str | None, site: str | None,
          read: bool = False, drop: MapElement | None = None) -> tuple[Action, MapView]:  # fmt: skip
    """`text`: the typed text (`type`), the key combo (`key`), the value (`choose`, `slide`) or on / off
    (`set`). `drop`: a drag's drop target (v1.29), judged as the drag's target: where it lands is what it does
    (a bin is a delete, a folder a move), with the dragged element's label as near text."""
    args: dict[str, Any] = {"cu": "map_act", "kind": kind, "element": element.id, "version": version,
                            "expected": expected, "role": element.role, "label": element.label or "",
                            "near": element.near or "", "inferred": int(element.inferred),
                            "sensitive": int(element.sensitive),
                            "frame": int(element.in_frame)}  # fmt: skip
    if kind == "drag":
        assert drop is not None
        args |= {"drop_element": drop.id, "drop_role": drop.role, "drop_label": drop.label or "",
                 "drop_near": drop.near or "", "drop_inferred": int(drop.inferred),
                 "drop_sensitive": int(drop.sensitive), "drop_frame": int(drop.in_frame)}  # fmt: skip
    verb = verb_of(kind, element.role)
    assert verb is not None
    if verb is Verb.PUT:
        args["text"], args["at"] = text or "", "end" if kind == "append" else "selection"
    elif verb is Verb.KEYS:
        args["combo"] = text or ""
    elif kind == "choose":  # v1.28: the item the user named (an option, a suggestion or an ISO date)
        args["item"] = text or ""
    elif kind == "set":
        args["state"] = text or ""
    elif kind == "slide":  # v1.29: the value the user named ("30%", "200", "max"); also the item the money
        args["value"] = args["item"] = text or ""  # and send rules read (security review: a $500 tip asks)
    action = Action(id=ActionId.new(), agent=agent, app=app, verb=verb, args=args, target=REF, turn=turn,
                    line_no=line_no)  # fmt: skip
    said = text if kind in ("type", "key", "choose", "set", "slide", "append") else None
    dropped = None if drop is None else {"element_id": drop.id, "judged": _judged(drop)}
    wire = {"point": None, "to": None, "text": said, "direction": None,
            "amount": None, "repeat": None, "duration_ms": None, "mods": None, "files": None,
            "integration": None,
            "map": {"map_version": version, "element_id": element.id, "kind": kind, "expected": expected,
                    "judged": _judged(element), "drop": dropped}}  # fmt: skip
    step = CuStep(shot_id=shot_id or NO_SHOT, member="map_act", args=wire, fingerprint=None)
    info = target_info(element)
    if drop is not None:
        landed = target_info(drop)
        near = " ".join(p for p in (landed.near, element.label) if p) or None
        info = TargetInfo(role=landed.role, label=landed.label, value=None, near=near,
                          secure=landed.secure or element.sensitive, context=None, subrole=landed.subrole,
                          in_web=True)  # fmt: skip
    focus = info if kind in ("type", "key", "append") else None
    typed = verb is Verb.PUT and kind == "choose"  # typed into a field: judged and listed as typing
    return action, MapView(step, target=info, focus=info if typed else focus, site=site,
                           kind="type" if typed else kind)  # fmt: skip
