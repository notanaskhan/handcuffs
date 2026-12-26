"""v1.25 live map tools in the computer-use loop (docs/engine/plan.md § 10.7: live map, then vision): `map`
reads the front window's elements (gated as a look), `press`, `type_into`, `choose` and `set` (v1.28 forms)
act on one element by id through
the gate (hc.cu.map_view) and the ticketed `input` member `map_act`, and answer with the effect the client
judged. Page text is fenced before the model sees it; the steps log gets closed values only (no label, value
or typed text). Errors are fixed text, never input echoed back.
"""

import asyncio
import contextlib
import re
from collections.abc import Awaitable
from typing import Any

from hc.core.action import Verb
from hc.core.refs import AppRef
from hc.cu import labels, settled, unchanged, yield_wait
from hc.cu.actions import CuAction
from hc.cu.effectful import leaves_label
from hc.cu.map_view import build
from hc.cu.parts import carries_fence
from hc.observe.fence import fence
from hc.providers.computer_use import CuResult
from hc.providers.map_tools import EXPECT, NAMES
from hc.wire.map import MapElement, MapResultBody

__all__ = ["NAMES", "describe", "guarded", "run", "trace"]

TEXT_MAX = 4000
WAIT_S = 14.0  # the client's verify waits up to 10 s for a page
WAITING_S = 1.0  # § 10.6: a page still not there after this shows "Housefly · Waiting for the page"
NO_MAP = "Error: call map first (ids belong to the latest map)."
NO_ID = "Error: that id isn't in the latest map; call map again."
NO_DROP = "Error: onto_id must be another element of the latest map; call map again."
NOT_SETTABLE = "Error: set works on a checkbox, a radio button or a switch; use press."
NOT_CHOOSABLE = ("Error: choose works on a dropdown, a list, a text field, a date field or a slider; "
                 "use press or set.")  # fmt: skip
NO_NEW_LINE = "Error: new_line works in a text area or editor only; that field holds one line."
LIST_SHOWN = ("A list of options is showing; nothing was chosen yet. Call map and press the option that "
              "matches.")  # fmt: skip
REFUSED = {
    "private_window": "Not allowed: a private browsing window is in front; stop and tell the user.",
    "private_mode": "Not allowed: Private mode.",
    "denied_app": "Not allowed: that app is off limits; tell the user.",
    "stopped": "Stopped by the user.",
}
BLOCKED = {
    "stale": "The page changed and that element is gone or moved; call map again.",
    "covered": "Something covers that element (a banner or dialog?); deal with it first, or call map again.",
    "disabled": "That element is disabled.",
    "secure_field": "Not allowed: that is a password or secure field; the user must do it.",
    "out_of_range": "That element is outside the visible page; scroll to it first.",
    "user_active": "Paused: the user is using the Mac.",
    "busy": "Paused: the user is using the Mac.",
}
SAID = {
    "address": "the address changed", "title": "the page title changed",
    "window": "a new tab or window opened",
    "dialog": "new elements appeared", "control": "the control changed", "text": "the field shows the text",
    "focus": "the focus moved", "layout": "the page changed", "none": "nothing changed",
}  # fmt: skip


def _role(role: str) -> str:
    words = re.findall(r"[A-Z][a-z]*", role.removeprefix("AX"))
    return " ".join(w.lower() for w in words) or "element"


def _line(e: MapElement) -> str:
    flags = [f for f, on in (("disabled", not e.enabled), ("focused", e.focused), ("selected", e.selected),
                             ("password", e.sensitive), ("name guessed", e.inferred),
                             ("in a frame", e.in_frame)) if on]  # fmt: skip
    # v1.29: a menu command's shortcut (the key grammar). Security review MEDIUM: never for a command that
    # sends, pays, deletes, quits or closes (a key step's gate can't see which command the keys run)
    if e.keys and not leaves_label(e.label):
        flags.append(f"shortcut {e.keys}")
    label = f' "{e.label}"' if e.label else ""
    where = f' in menu "{e.near}"' if e.menu and e.near and e.role == "AXMenuItem" else ""
    return f"#{e.id} {_role(e.role)}{label}{where}" + (f" ({', '.join(flags)})" if flags else "")


def describe(body: MapResultBody, tag: str) -> str:
    """The map as the model reads it: a fixed head, then the fenced element lines (page text)."""
    if body.status == "not_ready":
        return (
            "The page isn't ready yet (still loading); wait a moment and call map again, or use the "
            "screenshot."
        )
    if body.status == "no_web_content":
        return "This window has no page content the map can read; use the screenshot and computer actions."
    head = f"Map version {body.map_version}: {len(body.elements)} elements" + (
        " (more not shown)" if body.truncated else "") + ". Act with press or type_into by #id."  # fmt: skip
    return head + "\n" + fence("screen", "\n".join(_line(e) for e in body.elements), tag=tag)


async def guarded(runner: Any, call: dict[str, Any], toolset: str | None, tool_id: str) -> CuResult:
    """The loop's checks for a posting map tool (typed text never carries the fence tag; the user's own input
    pauses), then `run`. `map` itself is a look."""
    from hc.cu.calls import REASONS, _err

    if call.get("name") != "map":
        raw = call.get("input")
        data: dict[str, Any] = raw if isinstance(raw, dict) else {}
        said = data.get("text", data.get("value"))  # typed text, or a chosen value (v1.28)
        typed = said if isinstance(said, str) else None
        probe = CuAction(tool_id=tool_id, name="type", text=typed)
        if typed and carries_fence(probe, (runner.session.tag, *runner.state.fence_tags)):
            return _err(tool_id, toolset, "Not allowed here (deny.fence_text). Stop and tell the user.")
        if yield_wait.active(runner.io.inbox.cu):
            runner.state.paused = True
            return _err(tool_id, toolset, REASONS["user_active"])
    return await run(runner, call, toolset)


def trace(runner: Any, ms: dict[str, int]) -> dict[str, str] | None:
    """A map action's steps-log facts (plan § 7): kind, expected effect, target role, then the judged outcome,
    effect and route; the client's timings go into `ms`. Never a label, a value or typed text."""
    if runner.map_trace is None:
        return None
    facts = dict(runner.map_trace)
    outcome = getattr(runner.last_sent, "map", None)
    if outcome is not None:
        facts |= {"outcome": outcome.outcome, "effect": outcome.effect_seen, "route": outcome.route_used}
        t = outcome.timings
        ms |= {"find": t.find_ms, "check": t.check_ms, "verify": t.verify_ms}
    return facts


async def run(runner: Any, call: dict[str, Any], toolset: str | None) -> CuResult:
    tool_id, name = str(call.get("id", "")), call.get("name")
    raw = call.get("input")
    data: dict[str, Any] = raw if isinstance(raw, dict) else {}
    if name == "map":
        return await _map(runner, tool_id, toolset, data)
    if name == "pick":  # 2026-12-26: an item of the page's main list by place or value (hc.cu.map_pick)
        from hc.cu import map_pick

        return await map_pick.run(runner, tool_id, toolset, data)
    snap: MapResultBody | None = getattr(runner.state, "map", None)
    element_id = data.get("element_id")
    if snap is None or snap.status != "ok" or snap.map_version is None or snap.app is None:
        return CuResult(tool_id, toolset, text=NO_MAP, is_error=True)
    found = (e for e in snap.elements if e.id == element_id)
    element = next(found, None) if type(element_id) is int else None
    if element is None:
        return CuResult(tool_id, toolset, text=NO_ID, is_error=True)
    if name == "press":
        expect = data.get("expect")
        if expect not in EXPECT:
            return CuResult(tool_id, toolset, text="Error: expect must be one of " + ", ".join(EXPECT) + ".",
                            is_error=True)  # fmt: skip
        return await _act(runner, tool_id, toolset, snap, element, "click", str(expect), None)
    if name == "hover":  # v1.29: rest the pointer on it (a hover menu opens)
        if element.sensitive:
            return CuResult(tool_id, toolset, text=NO_ID, is_error=True)
        return await _act(runner, tool_id, toolset, snap, element, "hover", "menu", None)
    if name == "drag":  # v1.29: press, move and release on another element of the same map
        onto = data.get("onto_id")
        drop = next((e for e in snap.elements if e.id == onto), None) if type(onto) is int else None
        if drop is None or drop.id == element.id or element.sensitive or drop.sensitive:
            return CuResult(tool_id, toolset, text=NO_DROP, is_error=True)
        return await _act(runner, tool_id, toolset, snap, element, "drag", "any", None, drop=drop)
    if name == "set":
        on = data.get("on")
        if type(on) is not bool:
            return CuResult(tool_id, toolset, text="Error: on is true or false.", is_error=True)
        from hc.cu.reflex_target import STATES

        if element.role not in STATES or element.sensitive:
            return CuResult(tool_id, toolset, text=NOT_SETTABLE, is_error=True)
        return await _act(runner, tool_id, toolset, snap, element, "set", "control", "on" if on else "off")
    if name == "choose":
        value = data.get("value")
        if type(value) is not str or not 0 < len(value) <= 200 or any(c in value for c in "\r\n"):
            return CuResult(tool_id, toolset, text="Error: value is one line of at most 200 characters.",
                            is_error=True)  # fmt: skip
        from hc.cu.form_options import shown
        from hc.cu.reflex_target import CHOOSABLE, SLIDERS, searchy

        if element.role in SLIDERS and not element.sensitive:  # v1.29: a slider is set to the value
            return await _act(runner, tool_id, toolset, snap, element, "slide", "control", value)
        if element.role not in CHOOSABLE or element.sensitive:  # security review MEDIUM
            return CuResult(tool_id, toolset, text=NOT_CHOOSABLE, is_error=True)
        if searchy(element):  # a search box is typed, its suggestions never picked
            return await _act(runner, tool_id, toolset, snap, element, "type", "text", value)
        got = await _act(runner, tool_id, toolset, snap, element, "choose", "control", value)
        if not got.is_error and shown(getattr(runner.last_sent, "map", None)):
            return await _option(runner, tool_id, toolset, snap, element, value)
        return got
    text = data.get("text")
    if type(text) is not str or not text or len(text) > TEXT_MAX or any(c in text for c in "\r\n"):
        return CuResult(tool_id, toolset, text="Error: text is one line of at most 4000 characters; use "
                        "submit to press Return.", is_error=True)  # fmt: skip
    if data.get("at_end") is True:  # v1.32: after what the field holds, the caret at the end
        new_line = data.get("new_line") is True
        if new_line and element.role != "AXTextArea":
            return CuResult(tool_id, toolset, text=NO_NEW_LINE, is_error=True)
        typed = await _act(runner, tool_id, toolset, snap, element, "append", "text",
                           ("\n" if new_line else "") + text)  # fmt: skip
    else:
        typed = await _act(runner, tool_id, toolset, snap, element, "type", "text", text)
    if typed.is_error or data.get("submit") is not True:
        return typed
    # Return through the vision key step: the gate reads the real focus facts (search box or send) there
    shot = runner.state.shot.result.body.shot_id if runner.state.shot is not None else None
    if shot is None:
        return CuResult(tool_id, toolset, text=f"{typed.text} Return was not pressed: take a screenshot.")
    halted = await runner._post(CuAction(tool_id=tool_id, name="key", combos=("return",)), "return", toolset,
                                shot)  # fmt: skip
    if halted is not None:
        return CuResult(tool_id, toolset, text=f"{typed.text} Then Return: {halted.text}", is_error=True)
    return CuResult(tool_id, toolset, text=f"{typed.text} Then pressed Return.")


async def _option(runner: Any, tool_id: str, toolset: str | None, snap: MapResultBody, element: MapElement,
                  value: str) -> CuResult:  # fmt: skip
    """The list a `choose` left showing: its matching option pressed here as its own gated step
    (hc.cu.form_options), so the next field isn't clicked while the list still covers it (live 2026-12-26:
    "From" left its list open over "To"; the click on "To" landed on the list). The planner's ids keep
    meaning what its own `map` said: the look made for the option doesn't replace its map."""
    from hc.cu import form_options, reflex

    async def look(text: str) -> MapResultBody | None:
        return await reflex.look(runner, text=text)

    try:
        got = await form_options.press(runner, element, value, look)
    finally:
        runner.state.map = snap
    if got is None:
        return CuResult(tool_id, toolset, text=LIST_SHOWN)
    if got.verb is Verb.DONE:
        return CuResult(tool_id, toolset, text="Done: chose the matching option; call map before the next "
                        "field if the page moved.")  # fmt: skip
    return CuResult(tool_id, toolset, text=got.text or LIST_SHOWN, is_error=True)


async def _map(runner: Any, tool_id: str, toolset: str | None, data: dict[str, Any]) -> CuResult:
    text, boxes, menus = data.get("text"), data.get("boxes", False), data.get("menus", False)
    also = data.get("also")
    for said in (text, also):
        if said is not None and (type(said) is not str or not 0 < len(said) <= 120 or not said.isprintable()):
            return CuResult(tool_id, toolset, text="Error: text is up to 120 characters.", is_error=True)
    denied = await runner._gate_read(CuAction(tool_id=tool_id, name="map"), Verb.LOOK)
    if denied is not None:
        return CuResult(tool_id, toolset, text=denied, is_error=True)
    # v1.30: a named search also lists plain named elements (a hover trigger, a drag's ends: press false)
    named = text is not None or also is not None
    got = await (runner.client.map(text=text, boxes=boxes is True, menus=menus is True, plain=True, also=also)
                 if named else runner.client.map(text=text, boxes=boxes is True, menus=True) if menus is True
                 else runner.client.map(text=text, boxes=boxes is True))  # fmt: skip
    if got is None:
        return CuResult(tool_id, toolset, text="Error: the map couldn't be read; use the screenshot.",
                        is_error=True)  # fmt: skip
    body: MapResultBody = got.body
    if body.status == "refused":
        why = REFUSED.get(body.reason or "", "Error: the map couldn't be read; use the screenshot.")
        return CuResult(tool_id, toolset, text=why, is_error=True)
    runner.state.map = body
    return CuResult(tool_id, toolset, text=describe(body, runner.session.tag))


async def _act(runner: Any, tool_id: str, toolset: str | None, snap: MapResultBody, element: MapElement,
               kind: str, expected: str, text: str | None, *,
               drop: MapElement | None = None) -> CuResult:  # fmt: skip
    from hc.cu.calls import REASONS, USER_ACTIVE  # the loop's own refusal texts

    if runner.state.steps >= runner.cap:
        runner.capped = True
        return CuResult(tool_id, toolset, text="Error: the step limit for this task was reached.",
                        is_error=True)  # fmt: skip
    assert snap.app is not None and snap.map_version is not None
    front = runner._front()
    name = front.name if front.bundle_id == snap.app.bundle_id else snap.app.bundle_id
    app = AppRef(bundle_id=snap.app.bundle_id, pid=snap.app.pid, name=name[:255])
    shot = runner.state.shot.result.body.shot_id if runner.state.shot is not None else None
    action, view = build(kind, element, version=snap.map_version, expected=expected, text=text,
                         agent=runner.session.agent, app=app, turn=runner.turn, line_no=runner._line(),
                         shot_id=shot, site=snap.site, drop=drop)  # fmt: skip
    cu = CuAction(tool_id=tool_id, name="map_act")
    runner.map_trace = {"kind": kind, "expected": expected, "role": element.role}  # closed values only
    try:
        step = runner.submit_step(cu, toolset, action, view, wait_s=WAIT_S)
        got = await (waiting(runner, step) if expected == "page" else step)
    finally:
        runner.map_trace = None
    runner.kinds.append(settled.OTHER)
    sent = runner.last_sent
    if got is not None:  # denied, held, refused, stopped: the loop's fixed texts
        reason = getattr(sent, "reason", None)
        if sent is not None and reason in BLOCKED:
            if reason in USER_ACTIVE:
                runner.state.paused = True
            return CuResult(tool_id, toolset, text=BLOCKED[reason], is_error=True)
        result: CuResult = got
        return result
    outcome = getattr(sent, "map", None)
    if outcome is None:
        return CuResult(tool_id, toolset, text=REASONS["unsupported"], is_error=True)
    seen = SAID.get(outcome.effect_seen, "something changed")
    ms = outcome.timings
    timing = f"({ms.find_ms + ms.check_ms + ms.act_ms} ms to act, {ms.verify_ms} ms to check)"
    if outcome.outcome == "confirmed" and outcome.effect_seen == "none" and kind in ("choose", "set"):
        return CuResult(tool_id, toolset, text=f"Done: it was already set that way {timing}.")
    if outcome.outcome == "confirmed":
        _remember(runner, snap, element, kind, outcome.effect_seen)
        return CuResult(tool_id, toolset, text=f"Done: {seen} {timing}.")
    if unchanged.effectful(runner.last_decision):  # § 9: an unconfirmed send or purchase is never repeated
        runner.state.unchanged = "map_act"
        return CuResult(tool_id, toolset, text=unchanged.UNSURE, is_error=True)
    if outcome.outcome == "no_effect":
        runner.state.unchanged = "map_act"
        return CuResult(tool_id, toolset, text=f"No effect: nothing changed {timing}. Try another way.")
    return CuResult(tool_id, toolset, text=f"Unsure: {seen}, but not what was expected {timing}. Look at the "
                    "screen before going on.")  # fmt: skip


def _remember(runner: Any, snap: MapResultBody, element: MapElement, kind: str, effect: str) -> None:
    """2026-12-26: a press of a link, or of the item `pick` chose, that opened a page is remembered for a
    correction ("no, the second one" goes back to this page first: hc.cu.reflex_back)."""
    from hc.cu import reflex_back

    picked = runner.state.picked == (snap.map_version, element.id)
    if kind == "click" and effect in reflex_back.NAVIGATED and (element.role == "AXLink" or picked):
        reflex_back.pressed(str(runner.session.agent.id), snap, effect)


async def waiting(runner: Any, step: Awaitable[Any], after_s: float = WAITING_S) -> Any:
    """Runs `step`; when it takes longer than `after_s` (a page still loading), the cursor label says so
    (fixed text only), and the step's own label comes back once the answer is in."""
    overlay: Any = getattr(getattr(runner.session, "acts", None), "overlay", None)
    agent = str(runner.session.agent.id)

    async def show() -> bool:
        await asyncio.sleep(after_s)
        return bool(await overlay.notice(agent, labels.label(runner.session.agent.name, labels.PAGE_WAIT)))

    shown = asyncio.ensure_future(show()) if overlay is not None else None
    before = overlay.state.of(agent).notice if overlay is not None else None
    try:
        return await step
    finally:
        if shown is not None:
            if shown.done() and not shown.cancelled() and shown.exception() is None and shown.result():
                with contextlib.suppress(Exception):
                    await overlay.notice(agent, before)
            else:
                shown.cancel()
