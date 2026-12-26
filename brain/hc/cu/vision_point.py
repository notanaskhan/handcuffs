"""The vision route of a reflex (docs/engine/plan.md § 10.7: integration -> direct address -> live map ->
vision). When the live map has no target for "click <name>" (a canvas, map tiles, an unlabelled icon button,
an image without accessibility), one small model call finds it in a crop. Security review: only when nothing
on the map has the name at all (several candidates are never the model's guess), and never for words that
name a send, payment, spend, submit or delete or show money (an unlabelled point gives the gate nothing to
read: the planner's turn); the hit test runs twice and both must agree.

1. a fresh turn shot (its `display` size maps the map's global points onto shot pixels), then a zoom of the
   web area's visible part (one small JPEG, the only image sent);
2. the model gets the crop and the user's words (fenced) and answers one point with a confidence
   (hc.engine.vision: strict contract; unsure or not found is no point);
3. the hit test at that point is checked against the request (hc.engine.vision.agrees): a labelled element
   with another name, a field, a secure element or nothing readable: no click, the planner's turn; an
   unlabelled element (canvas, image, icon box) or one named as asked: the click goes through the gate as
   the vision `left_click` with those hit facts (the same hit -> gate -> ticket -> client path as the
   planner's clicks, with the client's stale-click guard);
4. the effect is checked: the client's "did the window change" first, else the same crop again (pixels
   changed: weaker evidence; never for an effectful click, nor for a region that changed by itself between
   two crops before the click). Nothing changed: the planner's turn; an unconfirmed effectful click stops
   (§ 9, never repeated).

Cost: the call's tokens go to the task's `vision` spend (the cost line and `cu_end`). Nothing from the page or
the image is logged; the trace keeps closed values and timings only.
"""

import asyncio
import time
from typing import Any, Final, Literal

from hc.core.action import Verb
from hc.cu import gate_action, settled, unchanged
from hc.cu.actions import CuAction
from hc.cu.calls import capture, image_of
from hc.cu.effectful import effectful_label
from hc.cu.view import CuView, target_info
from hc.engine import resolve, vision
from hc.providers.base import ProviderError
from hc.safety.label_words import fold, money
from hc.safety.name_floor import floor_words
from hc.session.task_loop import Finish
from hc.wire.map import MapResultBody

TIMEOUT_S: Final = 8.0
# Engine R3 item 4 (plan § 2: signals, not fixed waits): after a click the window didn't answer, the crop
# is looked at again every LOOK_S until its pixels differ, at most LOOKS times (was one look after 0.35 s).
LOOK_S: Final = 0.1
LOOKS: Final = 5
DONE: Final = "Done."
TOOL: Final = "reflex_vision"


def unmapped(reflex: Any, snap: MapResultBody) -> bool:
    """Vision only when nothing on the map has the name at all (security review HIGH 3): several labelled
    candidates with no clear winner, or a disabled one, are never left to the model's guess."""
    m = resolve.match(reflex.name, snap.elements, view=snap.view)
    return m.winner is None and not m.candidates and m.reason != "disabled"


def effectful_words(*texts: str) -> bool:
    """The user's words for the target name a send, a payment, a spend, a submit or a delete, or show money
    (security review HIGH 2): an unlabelled point gives the gate nothing to read, so such a click never runs
    from vision (the planner's turn, with its own look and the gate's cards)."""
    return any(t and (effectful_label(t) or floor_words(t) or money([t], fold(t))) for t in texts)


async def attempt(runner: Any, settings: Any, said: str, name: str, snap: MapResultBody,
                  trace: Any) -> Finish | None:  # fmt: skip
    """The vision route's end of the task, or None (the planner's turn: nothing was clicked, or the click
    changed nothing that matters)."""
    provider = getattr(settings, "cu_provider", None)
    ask = getattr(provider, "point", None)
    if ask is None or runner.session.stopped:
        return None
    if effectful_words(name, said):
        trace.end = "vision_effectful"
        return None
    began = time.monotonic()
    found = await _locate(runner, ask, said, name, snap, trace)
    trace.vision_ms = int((time.monotonic() - began) * 1000)
    if found is None:
        return None
    point, shot_id, region, before = found
    clicked = await _click(runner, point, shot_id, name, trace)
    if clicked is not True:
        return clicked
    effectful = unchanged.effectful(runner.last_decision)
    if getattr(runner.last_sent, "changed", None) is True:
        trace.end, trace.evidence, trace.outcome = "done", "window", "confirmed"
        return Finish(Verb.DONE, DONE)
    # pixels alone never confirm an effectful click (review M); weaker evidence (§ 10.6)
    if before is not None and not effectful and await _pixels_moved(runner, region, before):
        trace.end, trace.evidence, trace.outcome = "done", "pixels", "confirmed"
        return Finish(Verb.DONE, DONE)
    trace.outcome = "no_effect" if before is not None else "uncertain"
    if effectful:  # § 9: never repeated
        trace.end = "unsure_effectful"
        return Finish(Verb.FAIL, unchanged.UNSURE)
    trace.end = "vision_no_effect"
    runner.state.pressed = (
        name,
        "point",
        trace.outcome,
    )  # seam review M(d): the planner hears it was pressed
    return None


async def _pixels_moved(runner: Any, region: Any, before: int) -> bool:
    """The crop's pixels differ from `before` within LOOKS looks LOOK_S apart (ends early on a stop or a
    failed capture)."""
    for _ in range(LOOKS):
        await asyncio.sleep(LOOK_S)
        if runner.session.stopped:
            return False
        after, _ = await capture(runner.client, runner.state, "zoom", region)
        image = after.result.body.image if after is not None else None
        if image is None:
            return False
        if hash(image.data) != before:
            return True
    return False


async def _click(runner: Any, point: tuple[int, int], shot_id: str, name: str,
                 trace: Any) -> Finish | Literal[True] | None:  # fmt: skip
    """The vision left_click: the hit test again, whose facts the gate judges and which must still agree
    (security review MEDIUM), then the gate and the ticketed input. True when it was done; a Finish that
    ends the task; None for the planner's turn."""
    runner.last_sent = runner.last_decision = None
    cu = CuAction(tool_id=TOOL, name="left_click", point=point)
    hit = await runner.client.hit(shot_id, point)
    facts = hit.body.facts if hit is not None and hit.body.status == "ok" else None
    if facts is None or vision.agrees(name, facts) not in ("named", "unlabelled"):
        trace.end, trace.outcome = "vision_disagrees", "blocked"
        return None
    app = runner._front(facts.bundle_id, facts.pid) if facts.bundle_id else runner._front()
    action, step = gate_action.build(cu, combo=None, shot_id=shot_id, fingerprint=facts.fingerprint,
                                     agent=runner.session.agent, app=app, turn=runner.turn,
                                     line_no=runner._line(), targeted=True,
                                     front=runner._front().bundle_id)  # fmt: skip
    view = CuView(step, target=target_info(facts), site=facts.site)
    halted = await runner.submit_step(cu, None, action, view, hit=hit, point=point)
    runner.kinds.append(settled.OTHER)
    if halted is None:
        return True
    trace.outcome = "blocked"
    sent = runner.last_sent
    if halted.text == unchanged.UNSURE:  # an effectful click that changed nothing: never again
        trace.end = "unsure_effectful"
        return Finish(Verb.FAIL, unchanged.UNSURE)
    if sent is None:  # denied, held, declined or stopped: that answer ends the task
        trace.end = "refused"
        return Finish(Verb.FAIL, halted.text)
    trace.end = "vision_not_done"  # the client refused (the point went stale): the planner's turn
    return None


Found = tuple[tuple[int, int], str, tuple[int, int, int, int], int | None]


async def _locate(runner: Any, ask: Any, said: str, name: str, snap: MapResultBody,
                  trace: Any) -> Found | None:  # fmt: skip
    """(shot point, shot id, crop region, crop digest) where the model's point agrees with the hit test."""
    shot, _ = await capture(runner.client, runner.state)
    if shot is None or shot.result.body.shot_id is None:
        trace.end = "vision_no_shot"
        return None
    body = shot.result.body
    shot_id: str = shot.result.body.shot_id
    region = vision.crop(snap.view, body.display, body.width, body.height)
    zoomed = (await capture(runner.client, runner.state, "zoom", region))[0] if region is not None else None
    image = image_of(zoomed.result) if zoomed is not None else None
    if region is None or zoomed is None or image is None:
        trace.end = "vision_no_crop"
        return None
    zb = zoomed.result.body
    system, text = vision.prompt(said, name, tag=runner.session.tag, width=zb.width, height=zb.height)
    try:
        turn = await asyncio.wait_for(ask(system, text, image), TIMEOUT_S)
    except TimeoutError, ProviderError, ValueError, TypeError:
        trace.end = "vision_failed"
        return None
    spend = getattr(runner, "vision_spend", None)
    if spend is not None:
        spend.add(turn.usage, turn.model_ms)
    trace.vision_calls += 1
    got = vision.read_reply(turn.text, zb.width, zb.height)
    if got is None:
        trace.end = "vision_none"
        return None
    trace.confidence = got.confidence
    point = vision.to_shot(got, region, zb.width, zb.height)
    hit = await runner.client.hit(shot_id, point)
    facts = hit.body.facts if hit is not None and hit.body.status == "ok" else None
    trace.vision = vision.agrees(name, facts)
    if trace.vision not in ("named", "unlabelled"):  # the map disagrees: never clicked
        trace.end = "vision_disagrees"
        return None
    assert zb.image is not None
    # review MEDIUM: a region that changes by itself (video, animation) proves nothing by its pixels later
    again, _ = await capture(runner.client, runner.state, "zoom", region)
    redrawn = again.result.body.image if again is not None else None
    same = redrawn is not None and redrawn.data == zb.image.data
    return point, shot_id, region, hash(zb.image.data) if same else None
