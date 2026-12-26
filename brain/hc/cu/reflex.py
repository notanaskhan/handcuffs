"""Reflexes (docs/engine/plan.md § 10.4, § 10.7): a simple command on the current page runs without a planner
call. The first route of a computer-use task (hc.cu.loop), Live only:

1. hc.engine.resolve.heard reads the words ("click Continue", "select the first option", "the cheapest"); a
   bigger request is the planner's at once;
2. the live map with lists (one `map` request, gated as a look); not ready or no web content: the planner's;
3. hc.cu.reflex_target picks the element (Lists, the Resolver, the fast model only for an unclear choice
   among listed ids); "the first one" scrolled out of view scrolls back to it first, and a named target found
   outside the visible part (v1.27 `beyond`) is scrolled to first;
4. a consent banner in the way is answered first (reject / necessary only, else close; accept only when it
   blocks the target: hc.engine.consent), also after a `covered` answer;
5. the press (or focus / type) through the gate as a `map_act` with its expected effect stated (hc.cu.map_run:
   the same gate, ticket and checks as the planner's map tools), then the client's verdict:
   confirmed ends the task; noEffect, uncertain or anything unclear hands over to the planner loop, except an
   uncertain send, purchase or delete, which stops (§ 9: never repeated).
6. Release 2 item 3 (hc.cu.reflex_back): "back" is a gated browser back; a correction ("no, the second one",
   "instead, the cheapest") after a press that opened another page goes back to that press's page first.
   A carried follow-up is read by its own words only (hc.session.follow_ups.said).
7. 2026-12-26: a simple compound ("add the cheapest to the basket", "go to <site>, open the first result and
   click Next": hc.engine.chain) runs part by part (hc.cu.reflex_chain); a part that hands over gives the
   planner the request with a note of the parts already done.
Nothing here reads or logs page text beyond the fenced pick prompt.
"""

import datetime as dt
import time
from dataclasses import dataclass, field
from typing import Any, Final

from hc.core.action import Verb
from hc.core.ids import TurnId
from hc.cu import (
    form_dates,
    form_fill,
    form_options,
    hints,
    map_run,
    reflex_back,
    reflex_chain,
    reflex_motion,
    reflex_target,
    unchanged,
    vision_point,
)
from hc.cu.actions import CuAction
from hc.cu.calls import Runner, capture
from hc.cu.effectful import effectful_label
from hc.engine import chain, consent, resolve
from hc.engine.lists import box
from hc.safety.gate import Mode
from hc.session.follow_ups import said as own_words
from hc.session.task_loop import Finish
from hc.wire.map import MapResultBody

RUNS: Final = frozenset(
    {
        "press",
        "press_item",
        "extreme",
        "focus",
        "type",
        "that",
        "back",
        "choose",
        "set",
        "fill",
        "menu",
        "hover",
        "hover_menu",
        "drag",
    }
)
SCROLLS: Final = 4
TOOL: Final = "reflex"
STOPPED_UNSURE: Final = "Stopped: I'm not sure what the banner's button did; check the screen."
STOPPED_BANNER: Final = "Stopped: the banner's button may have sent or bought something; check the screen."
DONE: Final = {
    "window": "Done: it opened in a new tab or window.",
    "text": "Typed it.",
    "none": "It was already set that way.",
}  # v1.28: choose / set found it as asked
WENT_BACK: Final = "Went back."


@dataclass
class Trace:
    """The steps log's `reflex` record (closed values and timings only: no label, no typed text)."""

    kind: str
    began: float = field(default_factory=time.monotonic)
    end: str = "no_map"
    confidence: float | None = None
    outcome: str | None = None
    banner: str | None = None
    scrolls: int = 0
    map_ms: int = 0
    choose_ms: int = 0
    first_action_ms: int | None = None
    vision_ms: int = 0  # R3 (§ 10.7): the vision route's look, model call and check
    vision_calls: int = 0
    vision: str | None = None  # hc.engine.vision.agrees (closed)
    evidence: str | None = None  # the vision click's effect: window | pixels


async def attempt(session: Any, task: str, io: Any, settings: Any, client: Any, state: Any, *,
                  diag: Any = None, run: str = "", vision_spend: Any = None) -> Finish | None:  # fmt: skip
    """The reflex's end of the task, or None: the planner loop runs as before (nothing was done, or the
    last step changed nothing that matters)."""
    if session.ctx.mode is not Mode.LIVE or getattr(settings, "loop", True) is not True:
        return None
    task = own_words(task)  # a carried follow-up: the user's words, not the previous task's context
    reflex = resolve.heard(task)
    if reflex is None and (parts := chain.chain(task)) is not None:  # a simple compound, part by part
        return await reflex_chain.run(session, task, io, settings, client, state, parts, one,
                                      diag=diag, run=run, vision_spend=vision_spend)  # fmt: skip
    if reflex is None or reflex.kind not in RUNS:
        return None
    return await one(session, task, reflex, io, settings, client, state, diag=diag, run=run,
                     vision_spend=vision_spend)  # fmt: skip


async def one(session: Any, task: str, reflex: Any, io: Any, settings: Any, client: Any, state: Any, *,
              diag: Any = None, run: str = "", vision_spend: Any = None) -> Finish | None:  # fmt: skip
    """One parsed reflex on the current page (its own steps-log `reflex` record)."""
    trace = Trace(reflex.kind)
    runner = Runner(session, io, client, state, TurnId.new(), cap=settings.max_steps, diag=diag, run=run)
    runner.vision_spend = vision_spend  # R3: the vision route's model calls (the task's cost line, cu_end)
    try:
        return await _run(runner, settings, task, reflex, trace)
    finally:
        trace.first_action_ms = state.first_action_ms
        if diag is not None and hasattr(diag, "reflex"):
            diag.reflex(agent=session.agent.id, run=run, kind=trace.kind, end=trace.end,
                        confidence=trace.confidence, outcome=trace.outcome, banner=trace.banner,
                        ms={"map": trace.map_ms, "choose": trace.choose_ms, "scrolls": trace.scrolls,
                            **({"vision": trace.vision_ms} if trace.vision_calls else {}),
                            "total": int((time.monotonic() - trace.began) * 1000),
                            **({} if trace.first_action_ms is None
                               else {"first_action": trace.first_action_ms})})  # fmt: skip


async def _run(runner: Runner, settings: Any, task: str, reflex: Any, trace: Trace) -> Finish | None:
    session, state = runner.session, runner.state

    async def mapped() -> MapResultBody | None:
        began = time.monotonic()
        named = reflex.name if reflex.kind == "press" and reflex.name and len(reflex.name) <= 120 else None
        got = await look(runner, text=named, menus=reflex.kind == "menu")
        trace.map_ms += int((time.monotonic() - began) * 1000)
        return got

    if reflex.kind == "fill":  # one gated step per part, in order; the first that fails stops the run
        trace.end = "fill"
        filled = await form_fill.run(runner, settings, reflex.parts, lambda **kw: look(runner, **kw))
        trace.end = "done" if filled.verb is Verb.DONE else "stopped"
        return filled
    if reflex.kind in reflex_motion.KINDS:  # R3: hover menus and drags
        return await reflex_motion.run(runner, reflex, trace, look)
    snap = await mapped()
    agent = str(session.agent.id)
    if (reflex.kind == "back" or reflex.correction) and reflex_back.typing_focus(snap):
        trace.end = "no_target"  # cmd+left in a field moves the caret: the planner's
        return None
    if reflex.kind == "back":
        went = await reflex_back.back(runner)
        trace.end = "done" if went else "not_done"
        reflex_back.forget(agent)
        return Finish(Verb.DONE, WENT_BACK) if went else None
    if reflex.correction and (last := reflex_back.navigated(agent, snap)) is not None:
        snap = await reflex_back.back_to(runner, last, mapped, snap)  # the page the corrected press was on
        if snap is None:
            trace.end = "back_failed"
            return None
    dismissed = restaled = False
    for _ in range(SCROLLS + 3):
        if snap is None or session.stopped:
            trace.end = "stopped" if session.stopped else "no_map"
            return None
        began = time.monotonic()
        plan = await reflex_target.choose(runner, settings, task, reflex, snap)
        trace.choose_ms += int((time.monotonic() - began) * 1000)
        if isinstance(plan, reflex_target.Scroll):
            trace.scrolls += 1
            if not await scroll_up(runner, plan.direction, plan.amount):
                trace.end = "scroll_failed"
                return None
            snap = await mapped()
            continue
        if plan is None:
            trace.end = "no_target"
            unmapped = bool(reflex.name) and snap is not None and reflex.kind == "press"
            unmapped = unmapped and snap is not None and vision_point.unmapped(reflex, snap)
            if unmapped and reflex.name and snap is not None:  # § 10.7: nothing on the map has the name
                return await vision_point.attempt(runner, settings, task, reflex.name, snap, trace)
            return None
        snap = plan.snap or snap  # a sweep that waited for its scroll mapped again
        trace.confidence = plan.confidence
        if not dismissed and (banner := _banner(snap)) is not None and banner.blocks(box(plan.element)):
            dismissed = True
            answered = await _dismiss(runner, snap, banner, plan, trace)
            if isinstance(answered, Finish):
                return answered
            if answered:
                snap = await mapped()
                continue
        got = await map_run._act(runner, f"{TOOL}_{state.steps + 1}", None, snap, plan.element, plan.kind,
                                 plan.expected, plan.text)  # fmt: skip
        outcome = getattr(runner.last_sent, "map", None)
        trace.outcome = outcome.outcome if outcome is not None else None
        if got.text == unchanged.UNSURE:
            trace.end = "unsure_effectful"
            return Finish(Verb.FAIL, unchanged.UNSURE)
        if got.is_error and runner.last_sent is None:  # security review M2: denied, declined or held
            trace.end = "refused"
            return Finish(Verb.FAIL, got.text)
        if plan.kind == "choose" and plan.text and form_options.shown(outcome):
            trace.end = "option"  # the list is showing: its option is pressed as its own gated step
            picked = await form_options.press(runner, plan.element, plan.text, lambda v: look(runner, text=v))
            trace.end = "done" if picked is not None and picked.verb is Verb.DONE else "handed_over"
            return picked
        if (day := _date(plan)) is not None and outcome is not None and outcome.outcome == "no_effect":
            trace.end = "calendar"  # the field ignored typing: work its calendar picker
            dated = await form_dates.calendar(runner, plan.element, day, lambda: look(runner, boxes=True))
            trace.end = "handed_over" if dated is None else "done" if dated.verb is Verb.DONE else "refused"
            return (
                dated  # a refused or unsure press there ends the task (form_dates.Ended), never the planner
            )
        if outcome is not None and outcome.outcome == "confirmed":
            trace.end = "done"
            reflex_target.remember(runner, snap, plan.element)
            reflex_back.pressed(agent, snap, outcome.effect_seen)
            return Finish(Verb.DONE, DONE.get(outcome.effect_seen, "Done."))
        if getattr(runner.last_sent, "reason", None) == "stale" and not restaled:
            restaled = True  # the page moved between the map and the press (nothing was posted): look again
            snap = await mapped()
            continue
        if getattr(runner.last_sent, "reason", None) == "covered" and not dismissed:
            dismissed = True
            snap = await mapped()
            banner = _banner(snap) if snap is not None else None
            answered = await _dismiss(runner, snap, banner, plan, trace) if snap and banner else False
            if isinstance(answered, Finish):
                return answered
            if answered:
                snap = await mapped()
                continue
        trace.end = "not_done" if outcome is None else "handed_over"
        if outcome is not None and outcome.outcome in ("uncertain", "no_effect"):  # seam review M(d)
            state.pressed = (
                f"{plan.element.role} {plan.element.label or ''}".strip(),
                "map",
                outcome.outcome,
            )
        return None
    trace.end = "too_many_tries"
    return None


def _date(plan: reflex_target.Plan) -> dt.date | None:
    """The day a `choose` into a text field sets (an ISO value), else None."""
    if plan.kind != "choose" or plan.element.role not in reflex_target.DATES or not plan.text:
        return None
    try:
        return dt.date.fromisoformat(plan.text) if len(plan.text) == 10 else None
    except ValueError:
        return None


async def look(runner: Runner, text: str | None = None, boxes: bool = False, menus: bool = False,
               plain: bool = False, also: str | None = None) -> MapResultBody | None:  # fmt: skip
    """The front app's map with lists (gated as a look, like the planner's `map`), or None. `text`: a press
    by name also searches that name outside the visible part (v1.27 `beyond`), to scroll to it. `boxes`:
    plain clickable boxes too (a calendar's day cells). `menus` (v1.29): the menu bar's commands too. v1.30
    `plain`: named elements without a press action too (a hover trigger, a drag's ends); `also`: a second
    name (a drag's drop target)."""
    if await runner._gate_read(CuAction(tool_id=f"{TOOL}_map", name="map"), Verb.LOOK) is not None:
        return None
    got = await (runner.client.map(text=text, lists=True, plain=True, also=also) if text and plain else
                 runner.client.map(text=text, lists=True, beyond=True) if text else
                 runner.client.map(lists=True, boxes=True) if boxes else
                 runner.client.map(lists=True, menus=True) if menus else
                 runner.client.map(lists=True))  # fmt: skip
    body: MapResultBody | None = got.body if got is not None else None
    if body is None or body.status != "ok" or body.map_version is None or body.app is None:
        return None
    runner.state.map = body
    return body


def _banner(snap: MapResultBody) -> consent.Banner | None:
    return consent.find(snap, reject=hints.words("consent", "reject"), close=hints.words("consent", "close"),
                        accept=hints.words("consent", "accept"),
                        banner=hints.words("consent", "banner"))  # fmt: skip


async def _dismiss(runner: Runner, snap: MapResultBody, banner: consent.Banner, plan: reflex_target.Plan,
                   trace: Trace) -> bool | Finish:  # fmt: skip
    """True when the banner was answered; a Finish when that press must end the task (security review H1:
    an unconfirmed or effectful press is never followed by more steps; seam review M(f): nor a press the
    gate denied or held or the user declined)."""
    choice = banner.choice(box(plan.element))
    trace.banner = choice[1] if choice is not None else None
    element = reflex_target.by_id(snap, choice[0]) if choice is not None else None
    if element is None or effectful_label(element.label):
        return False
    got = await map_run._act(runner, f"{TOOL}_banner", None, snap, element, "click", "any", None)
    if got.text == unchanged.UNSURE:
        trace.end = "unsure_effectful"
        return Finish(Verb.FAIL, unchanged.UNSURE)
    if got.is_error and runner.last_sent is None:  # seam review M(f): denied, held or declined: it ends here
        trace.end = "refused"
        return Finish(Verb.FAIL, got.text)
    if unchanged.effectful(runner.last_decision):
        trace.end = "unsure_effectful"
        return Finish(Verb.FAIL, STOPPED_BANNER)
    outcome = getattr(runner.last_sent, "map", None)
    if outcome is not None and outcome.outcome == "uncertain":  # never guess on past a banner press
        trace.end = "unsure_effectful"
        return Finish(Verb.FAIL, STOPPED_UNSURE)
    return outcome is not None and outcome.outcome == "confirmed"


async def scroll_up(runner: Runner, direction: str = "up", amount: int = 10) -> bool:
    """One scroll in the middle of the window (a gated `scroll` step on a fresh screenshot): up to the list's
    first item, or toward a named target outside the visible part."""
    shot, _ = await capture(runner.client, runner.state)
    if shot is None or shot.result.body.shot_id is None:
        return False
    w, h = shot.result.body.width, shot.result.body.height
    cu = CuAction(tool_id=f"{TOOL}_scroll", name="scroll", point=(w // 2, h // 2), direction=direction,
                  amount=amount)  # fmt: skip
    halted = await runner._post(cu, None, None, shot.result.body.shot_id)
    return halted is None


__all__ = ["attempt", "look", "one", "scroll_up"]
