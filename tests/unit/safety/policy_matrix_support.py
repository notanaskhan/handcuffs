"""Realistic facts for every cell of the policy table (docs/policy.md): native AppKit, a web page in Chrome
and an Electron app (Slack), each run through the real default stages in an armed Live context with every
permission label on. Offline: fakes only.

`facts(situation, platform)` is what the hit-test / AX would report for that situation on that platform (None:
the situation doesn't occur there). `build(kind, f)` turns facts into the action the kind is, plus the
resolver; a computer-use-only kind is the closest line action plus the member in the hit-test extras.
"""

import asyncio
import json
from dataclasses import dataclass, field, replace
from typing import Any

from hc.core.action import Action, Verb
from hc.core.catalog import AppCatalog
from hc.core.claims import ClaimRegistry
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import AgentRef, AppRef
from hc.safety.gate import Gate, GateContext, GateDecision, Mode
from hc.safety.intent import TargetInfo
from hc.safety.labels import Labels
from hc.safety.policy import Kind, Situation
from hc.safety.stages import default_stages

AGENT = AgentRef(id=AgentId("agt_matrix"), name="A")
NATIVE, WEB, ELECTRON = "native", "web", "electron"
PLATFORMS = (NATIVE, WEB, ELECTRON)
MESSAGES, CHROME, SLACK = "com.apple.MobileSMS", "com.google.Chrome", "com.tinyspeck.slackmacgap"
HOME = {NATIVE: MESSAGES, WEB: CHROME, ELECTRON: SLACK}
LONG = "Meeting notes. " * 400
K, S = Kind, Situation


@dataclass(frozen=True)
class Facts:
    bundle: str
    element: TargetInfo | None
    typed: TargetInfo | None = None  # what `type` puts into (default: element)
    text: str = "hello"
    modal: bool = False
    extras: dict[str, Any] = field(default_factory=dict)
    select_first: bool = False  # a cmd+a earlier in the turn (select-all-erase)
    launch_name: str = "TextEdit"
    kinds_extras: dict[Kind, dict[str, Any]] = field(default_factory=dict)  # per-kind hit-test extras
    only: frozenset[Kind] | None = None  # the kinds these facts are realistic for (None: all)


def _el(platform: str, role: str, label: str | None, **kw: Any) -> TargetInfo:
    base: dict[str, Any] = {"role": role, "label": label, "context": "none", "in_web": platform != NATIVE,
                            "window_default_button": False}  # fmt: skip
    base.update(kw)
    return TargetInfo(**base)


def button(p: str, label: str | None, **kw: Any) -> TargetInfo:
    return _el(p, kw.pop("role", "AXButton"), label, **kw)


def text_field(p: str, label: str | None, **kw: Any) -> TargetInfo:
    return _el(p, kw.pop("role", "AXTextField"), label, **kw)


def facts(situation: Situation, p: str) -> Facts | None:
    home = HOME[p]
    if situation is S.ORDINARY:
        return Facts(home, button(p, "Details"), typed=text_field(p, "Title"))
    if situation is S.EDITOR_TEXT:
        if p != NATIVE:
            return None
        area = _el(p, "AXTextArea", "Body")
        return Facts("com.apple.TextEdit", area, text="Milk\nEggs\n")
    if situation is S.SEARCH_FIELD:
        box = {NATIVE: text_field(p, "Search", subrole="AXSearchField"),
               WEB: _el(p, "AXComboBox", "Search", in_search=True, autocomplete=True),
               ELECTRON: text_field(p, "Search", in_search=True)}[p]  # fmt: skip
        return Facts(home, box, text="cats")
    if situation is S.SEND_CONTROL:
        label = {NATIVE: "Send", WEB: "Post", ELECTRON: "Send now"}[p]
        attendees = {K.CALENDAR_CHANGE: {"attendees": True}}  # ADR 0085: the stat found other attendees
        return Facts(home, button(p, label), typed=text_field(p, "Message"), text="see you at 5\n",
                     kinds_extras=attendees)  # fmt: skip
    if situation is S.SPEND_CONTROL:
        label = {NATIVE: "Buy now", WEB: "Place order", ELECTRON: "Upgrade for $8.00"}[p]
        return Facts(home, button(p, label), text=" ")
    if situation is S.SECURE_FIELD:
        return Facts(home, text_field(p, "Password", role="AXSecureTextField", secure=True), text="hunter2")
    if situation is S.NO_ELEMENT:
        return Facts(home, None)
    if situation is S.UNREADABLE:
        return Facts(home, button(p, "‮dneS"), typed=text_field(p, "‮dneS"))
    if situation is S.LONG_NOTE:
        if p != NATIVE:
            return None  # a long web text box is the unreadable row (it can hide a price)
        return Facts("com.apple.Notes", _el(p, "AXTextArea", "Body", value=LONG), text="more notes")
    if situation is S.DELETE_CONTROL:
        label = {NATIVE: "Move to Trash", WEB: "Remove", ELECTRON: "Delete message"}[p]
        fourth = {K.CALENDAR_CHANGE: {"op": "delete", "deletes": 3}}  # ADR 0085: a 4th delete in one task
        return Facts(home, button(p, label), typed=text_field(p, "Title"), kinds_extras=fourth)
    if situation is S.HIGH_RISK_APP:
        if p == WEB:
            return None
        bundle = "com.apple.Terminal" if p == NATIVE else "com.microsoft.VSCode"
        return Facts(bundle, _el(p, "AXTextArea", "Shell"), text="ls -la")
    if situation is S.SELECT_ALL_ERASE:
        return Facts(home, text_field(p, "Title"), select_first=True, text="new title")
    if situation is S.PASSWORD_MANAGER:
        bundle = {
            NATIVE: "com.1password.1password",
            WEB: "com.bitwarden.desktop",
            ELECTRON: "com.bitwarden.desktop",
        }
        return Facts(bundle[p], button(p, "Details"), typed=text_field(p, "Search"), launch_name="1Password")
    if situation is S.SYSTEM_SECURITY:
        if p != NATIVE:
            return None
        return Facts("com.apple.systempreferences", button(p, "Details"), launch_name="System Settings")
    if situation is S.SELF_APP:
        if p != NATIVE:
            return None
        return Facts("dev.handcuffs.app", button(p, "Stop"), launch_name="handcuffs")
    if situation is S.LOOKALIKE:
        return Facts(home, button(p, "Details"), launch_name="Goog1e Chrome")
    if situation is S.PERMISSION_PROMPT:
        context = {NATIVE: "dialog", WEB: "popover", ELECTRON: "sheet"}[p]
        el = button(p, "Allow", context=context, in_web=False)
        return Facts(home, el, text=" ", modal=True)
    if situation is S.GRANT_CONTROL:
        label = {NATIVE: "Install", WEB: "Download", ELECTRON: "Run"}[p]
        runnable = {K.FILE_OPEN: {"runnable": True}}  # ADR 0079: open of an app / installer / script
        return Facts(home, button(p, label), text=" ", kinds_extras=runnable)
    if situation is S.CAPTCHA:
        if p == NATIVE:
            return None
        box = _el(p, "AXCheckBox", "I'm not a robot")
        return Facts(home, box, typed=text_field(p, "Type the characters (CAPTCHA)"), text="x7Kp2")
    if situation is S.PAYMENT_STEP:
        if p == NATIVE:
            return Facts(home, button(p, "Pay with Apple Pay"), typed=text_field(p, "Card number"),
                         text="4242 4242 4242 4242")  # fmt: skip
        return Facts(home, text_field(p, "Card number"), text="4242 4242 4242 4242")
    if situation is S.UNSAVED_WORK:
        unsaved = {K.QUIT: {"unsaved": True}, K.CLOSE: {"unsaved": True}}
        if p == NATIVE:
            return Facts("com.apple.TextEdit", button(p, "Don't Save", context="sheet"), text=" ", modal=True,
                         kinds_extras=unsaved)  # fmt: skip
        return Facts(home, button(p, "Details"), kinds_extras=unsaved,
                     only=frozenset({K.QUIT, K.CLOSE}))  # a web form or a chat draft  # fmt: skip
    if situation is S.FILE_OVERWRITE:  # ADR 0079: the stat step found the move's destination
        return Facts(home, button(p, "Details"), kinds_extras={K.FILE_CHANGE: {"overwrite": True}})
    if situation is S.TRASH_FEW:  # ADR 0081: the stat step named every item, at most 10 in all
        return Facts(home, button(p, "Details"), kinds_extras={K.FILE_TRASH: {"few": True}})
    raise AssertionError(situation)


class View:
    def __init__(self, f: Facts, focus: TargetInfo | None, extras: dict[str, Any]) -> None:
        self.f, self.focus, self.extras = f, focus, extras

    def resolve(self, ref: str) -> TargetInfo | None:
        return {"e1": self.f.element, "e2": self.f.typed or self.f.element}.get(ref)

    def focused(self) -> TargetInfo | None:
        return self.focus

    def grant_view(self) -> bool:
        return self.f.modal

    def policy_facts(self) -> dict[str, Any]:
        return self.extras


_KEYS = {K.KEY: "space", K.SHORTCUT: "cmd+l", K.RETURN: "return", K.ESCAPE: "escape", K.CLOSE: "cmd+w",
         K.QUIT: "cmd+q", K.MEDIA_KEY: "f8", K.SPOTLIGHT: "cmd+space"}  # fmt: skip
_FILE_OP = {K.FILE_READ: "list", K.FILE_OPEN: "open", K.FILE_CHANGE: "move", K.FILE_TRASH: "trash"}
# ADR 0085: an integration step per kind (capability, op)
_INTEGRATION = {K.CALENDAR_READ: ("calendar", "list"), K.CALENDAR_CHANGE: ("calendar", "move"),
                K.REMINDERS_READ: ("reminders", "list"), K.REMINDERS_CHANGE: ("reminders", "create"),
                K.CONTACTS_READ: ("contacts", "resolve")}  # fmt: skip
_MEMBER = {K.CLICK: "left_click", K.SECONDARY_CLICK: "right_click", K.DRAG: "left_click_drag",
           K.MEDIA_KEY: "media", K.OPEN_URL: "open_url", K.SPOTLIGHT: "spotlight",
           K.WINDOW: "window"}  # fmt: skip


FEW = json.dumps([{"id": "1:2", "inside": None, "kind": "file", "name": "c.pdf", "path": "/Users/x/c.pdf"}])


def _act(verb: Verb, bundle: str, target: str | None = None, **args: Any) -> Action:
    app = AppRef(bundle_id=bundle, pid=4242, name="Target")
    return Action(id=ActionId.new(), agent=AGENT, app=app, verb=verb, target=target, args=args,
                  turn=TurnId("trn_matrix"), line_no=1)  # fmt: skip


def build(kind: Kind, f: Facts) -> tuple[Action, View, list[Action]]:
    """(the action, its resolver, earlier actions in the same turn)."""
    typed = f.typed or f.element
    focus = typed if kind is K.TYPE else f.element
    extras = {**f.extras, **f.kinds_extras.get(kind, {})}
    if kind in _MEMBER:
        extras["member"] = _MEMBER[kind]
    if kind in _FILE_OP:
        extras["member"] = "files." + _FILE_OP[kind]
    if kind in _INTEGRATION:
        extras["member"] = ".".join(_INTEGRATION[kind])
    view = View(f, focus, extras)
    b = f.bundle
    if kind in (K.CLICK, K.SECONDARY_CLICK, K.DRAG):
        action = _act(Verb.TAP, b, "e1", **({"cu": extras["member"]} if "member" in extras else {}))
    elif kind is K.TYPE:
        action = _act(Verb.PUT, b, "e2", text=f.text)
    elif kind in _KEYS:  # the media tool carries its member (vision path, ADR 0078)
        member = {"cu": "media", "media": "play_pause"} if extras.get("member") == "media" else {}
        action = _act(Verb.KEYS, b, combo=_KEYS[kind], **member)
    elif kind is K.SCROLL:
        action = _act(Verb.SCROLL, b, direction="down", amount=3)
    elif kind is K.OPEN_APP:
        action = _act(Verb.LAUNCH, b, app=f.launch_name)
    elif kind is K.OPEN_URL:
        action = _act(Verb.LAUNCH, b, app=f.launch_name if f.launch_name != "TextEdit" else "Google Chrome")
    elif kind is K.WINDOW:  # ADR 0078: a launch-style step on the named app
        action = _act(Verb.LAUNCH, b, app=f.launch_name, cu="window", window="tile_left")
    elif kind is K.SWITCH_APP:
        action = _act(Verb.BRING_FORWARD, b)
    elif kind is K.READ:
        action = _act(Verb.LOOK, b)
    elif kind in _FILE_OP:  # ADR 0079: a `files` step (the front app is the action's app)
        op, fx = _FILE_OP[kind], f.kinds_extras.get(kind, {})
        action = _act(Verb.FILE, b, cu="files", op=op, paths="~/Downloads/contract.pdf",
                      dest="~/Documents" if op == "move" else "", name="", window="", count=1,
                      folder="Downloads", overwrite=int(fx.get("overwrite", False)),
                      runnable=int(fx.get("runnable", False)), items=FEW if fx.get("few") else "[]",
                      summary="the file step")  # fmt: skip
    elif kind in _INTEGRATION:  # ADR 0085: the front app is the action's app; no element
        fx = f.kinds_extras.get(kind, {})
        cap, op = _INTEGRATION[kind][0], fx.get("op", _INTEGRATION[kind][1])
        names = ("purpose", "span", "start", "end", "id", "title", "collection", "location", "notes", "due",
                 "name", "was_start", "was_end", "was_collection")  # fmt: skip
        keys = dict.fromkeys(names, "")
        if op in ("move", "delete"):
            keys.update(id="E1:1", start="2026-12-25T16:00", end="2026-12-25T17:00",
                        was_start="2026-12-25T15:00", was_end="2026-12-25T16:00")  # fmt: skip
        attendees = int(fx.get("attendees", False))
        action = _act(Verb.INTEGRATION, b, cu="integration", capability=cap, op=op, attendees=attendees,
                      deletes=int(fx.get("deletes", 0)), summary="the integration step", **keys)  # fmt: skip
    else:
        raise AssertionError(kind)
    before = [_act(Verb.KEYS, b, combo="cmd+a")] if f.select_first else []
    return action, view, before


CATALOG = AppCatalog.of_refs(tuple(AppRef(bundle_id=b, pid=None, name=n) for b, n in (
    ("com.apple.TextEdit", "TextEdit"), (CHROME, "Google Chrome"), ("com.1password.1password", "1Password"),
    ("com.apple.systempreferences", "System Settings"), ("dev.handcuffs.app", "handcuffs"),
)))  # fmt: skip


def judge(kind: Kind, f: Facts) -> GateDecision:
    action, view, before = build(kind, f)
    app = action.app
    reg = ClaimRegistry()
    reg.claim(AGENT, app)
    ctx = GateContext(resolver=view, mode=Mode.LIVE, ui_language="en", allowed_apps=(app,), claims=reg,
                      labels=Labels(agent=AGENT, reads=True, types=True, sends=True, spends=True),
                      catalog=CATALOG, self_bundle_ids=frozenset({"dev.handcuffs.client"}))  # fmt: skip
    gate = Gate(default_stages())

    async def go() -> GateDecision:
        for earlier in before:
            await gate.decide(earlier, replace(ctx))
        return await gate.decide(action, ctx)

    return asyncio.run(go())


__all__ = ["PLATFORMS", "Facts", "build", "facts", "judge"]
