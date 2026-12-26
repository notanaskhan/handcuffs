"""The vision route of a reflex (docs/engine/plan.md § 10.7: integration -> direct address -> live map ->
vision). When the live map has no target for "click <name>" (a canvas, map tiles, an unlabelled icon button,
an image without accessibility), one small model call finds it in a crop:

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
   changed: weaker evidence). Nothing changed: the planner's turn; an unconfirmed effectful click stops
   (§ 9, never repeated).

Cost: the call's tokens go to the task's `vision` spend (the cost line and `cu_end`). Nothing from the page or
the image is logged; the trace keeps closed values and timings only.
"""

import asyncio
import time
from typing import Any, Final

from hc.core.action import Verb
from hc.cu import unchanged
from hc.cu.actions import CuAction
from hc.cu.calls import capture, image_of
from hc.engine import vision
from hc.providers.base import ProviderError
from hc.session.task_loop import Finish
from hc.wire.map import MapResultBody

TIMEOUT_S: Final = 8.0
SETTLE_S: Final = 0.35  # the page's own redraw after a click, before the crop is compared
DONE: Final = "Done."
TOOL: Final = "reflex_vision"


async def attempt(runner: Any, settings: Any, said: str, name: str, snap: MapResultBody,
                  trace: Any) -> Finish | None:  # fmt: skip
    """The vision route's end of the task, or None (the planner's turn: nothing was clicked, or the click
    changed nothing that matters)."""
    provider = getattr(settings, "cu_provider", None)
    ask = getattr(provider, "point", None)
    if ask is None or runner.session.stopped:
        return None
    began = time.monotonic()
    found = await _locate(runner, ask, said, name, snap, trace)
    trace.vision_ms = int((time.monotonic() - began) * 1000)
    if found is None:
        return None
    point, shot_id, region, before = found
    runner.last_sent = runner.last_decision = None
    line = runner.line_no  # the gate's Action is built (a line number taken) only once the hit test passed
    halted = await runner._post(CuAction(tool_id=TOOL, name="left_click", point=point), None, None, shot_id)
    sent, gated = runner.last_sent, runner.line_no > line
    if halted is not None:
        trace.outcome = "blocked"
        if halted.text == unchanged.UNSURE:  # an effectful click that changed nothing: never again
            trace.end = "unsure_effectful"
            return Finish(Verb.FAIL, unchanged.UNSURE)
        if gated and sent is None:  # denied, held, declined or stopped: that answer ends the task
            trace.end = "refused"
            return Finish(Verb.FAIL, halted.text)
        trace.end = "vision_not_done"  # the point went stale, or the client refused: the planner's turn
        return None
    if getattr(sent, "changed", None) is True:
        trace.end, trace.evidence, trace.outcome = "done", "window", "confirmed"
        return Finish(Verb.DONE, DONE)
    await asyncio.sleep(SETTLE_S)
    after, _ = await capture(runner.client, runner.state, "zoom", region)
    image = after.result.body.image if after is not None else None
    if image is not None and hash(image.data) != before:
        trace.end, trace.evidence, trace.outcome = "done", "pixels", "confirmed"  # weaker (§ 10.6 "Unknown")
        return Finish(Verb.DONE, DONE)
    trace.outcome = "no_effect"
    if unchanged.effectful(runner.last_decision):
        trace.end = "unsure_effectful"
        return Finish(Verb.FAIL, unchanged.UNSURE)
    trace.end = "vision_no_effect"
    return None


Found = tuple[tuple[int, int], str, tuple[int, int, int, int], int]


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
    return point, shot_id, region, hash(zb.image.data)
