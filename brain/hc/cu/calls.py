"""vision-core: one tool call of a batch, end to end (design note § 1 step 2): parse and bounds-check,
hit-test at the point (or read the focus), build the gate's Action and view, `Session.submit` (the gate; a
card when it asks), then the ticketed `input` and its answer. Read-only members (screenshot, zoom,
cursor_position, wait) go through the gate too and post nothing. Every answer is a `CuResult`; its error
text is fixed (closed values only), never screen or model text echoed back.
"""

import asyncio
import dataclasses
import time
from dataclasses import dataclass, field
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.core.action import Action, Verb
from hc.core.browsers import is_browser
from hc.core.ids import ActionId
from hc.core.refs import AppRef
from hc.cu import (
    files_run,
    gate_action,
    integration_run,
    labels,
    map_run,
    recipient,
    send,
    send_hold,
    settled,
    unchanged,
    yield_wait,  # fmt: skip
)
from hc.cu.actions import NO_POINT, TOOLSET, CuAction, parse
from hc.cu.client import CuClient
from hc.cu.errors import CuParseError
from hc.cu.parts import carries_fence as _carries_fence
from hc.cu.parts import parts as _parts
from hc.cu.view import CuView, target_info
from hc.providers.computer_use import CuImage, CuResult
from hc.safety.cu_body import CuStep
from hc.session import heard
from hc.session.live_confirm import Declined, Halted
from hc.wire.codec import ScreenResult

HALT = "Not executed: an earlier computer action in this turn failed."
UNCHANGED = "Screen unchanged."
REASONS = {
    "stale": "Error: the element under this point changed; take a screenshot.",
    "out_of_range": "Error: that point is outside the screenshot.",
    "user_active": "Paused: the user is using the Mac.",
    "busy": "Paused: the user is using the Mac.",
    "secure_field": "Not allowed: that is a password or secure field; the user must do it.",
    "private_mode": "Not allowed: Private mode.",
    "denied_app": "Not allowed: that app is off limits; tell the user.",
    "unsupported": "Error: that action isn't supported here.",
    "not_running": "Error: that app isn't open; launch it first.",  # ADR 0078: a window step
    "private_window": (
        "Not allowed: a private browsing window is in front; nothing there is looked at or "
        "touched. Stop and tell the user."
    ),
    **files_run.REASONS,  # file-tools (ADR 0079)
}
NO_ELEMENT = ("Not allowed: nothing readable is at that point or has the keyboard focus, so it can't be "
              "checked. Click into a window or a field first, or use another way.")  # fmt: skip
NO_BROWSER = "Error: no browser is in front; give open_url the name of an installed browser as its app."
OPENS = frozenset({"launch", "open_url", "window"})  # nothing to hit-test: hard-deny resolves the app
USER_ACTIVE = frozenset({"user_active", "busy"})
OWN_SWITCH = ("The front app changed after the app you just opened came forward; nothing was done. Look at "
              "the fresh screenshot and continue.")  # fmt: skip


@dataclass
class Shot:
    result: ScreenResult
    digest: int


@dataclass
class State:
    """One task's computer-use state across turns."""

    shot: Shot | None = None
    pointer: tuple[int, int] | None = None
    start_title: str | None = None  # re-check HIGH 2: the front window's title at the task's first look
    steps: int = 0
    first_action_ms: int | None = None
    started: float = field(default_factory=time.monotonic)
    paused: bool = False
    integration_deletes: int = 0  # ADR 0085 security pass: calendar deletes done in this task
    stopped: bool = False
    last: str | None = None  # the last member the client did (a launch's activation can land late)
    refusal: str | None = None  # the last screen refusal's closed reason (private_window, ...)
    fence_tags: tuple[str, ...] = ()  # an early opening's own fence tag (hc.cu.prewarm): never typed back
    screen_ms: int = 0  # ADR 0077: time waiting for `screen` answers (every purpose)
    screens: int = 0
    gate_ms: int = 0  # ADR 0077: time in Session.submit for posting steps (a card's wait not included)
    unchanged: str | None = None  # ADR 0082: the last posted step's member when it changed nothing
    map: Any = None  # v1.25: the latest live map (MapResultBody) the model was shown


def _err(tool_id: str, toolset: str | None, text: str) -> CuResult:
    return CuResult(tool_id, toolset, text=text, is_error=True)


def image_of(shot: ScreenResult) -> CuImage | None:
    image = shot.body.image
    return None if image is None else CuImage(image.media_type, image.data)


async def capture(client: CuClient, state: State, purpose: str = "turn",
                  region: tuple[int, int, int, int] | None = None) -> tuple[Shot | None, bool]:  # fmt: skip
    """A fresh screen (and whether it differs from the last one), or None."""
    began = time.monotonic()
    got = await client.screen(purpose, region)
    state.screen_ms += int((time.monotonic() - began) * 1000)
    state.screens += 1
    state.refusal = got.body.reason if got is not None and got.body.status == "refused" else None
    if got is None or got.body.status != "ok" or got.body.image is None:
        return None, False
    shot = Shot(got, hash(got.body.image.data))
    changed = state.shot is None or state.shot.digest != shot.digest
    if purpose == "turn":
        state.shot = shot
        ctx = got.body.context
        if state.start_title is None and ctx is not None and isinstance(ctx.window_title, str):
            state.start_title = ctx.window_title
        if got.body.cursor is not None:
            state.pointer = (got.body.cursor.x, got.body.cursor.y)
    return shot, changed


class Runner:
    """Runs the calls of one batch for one session and turn."""

    def __init__(self, session: Any, io: Any, client: CuClient, state: State, turn: Any, *, cap: int,
                 diag: Any = None, run: str = "") -> None:  # fmt: skip
        self.session, self.io, self.client, self.state = session, io, client, state
        self.turn, self.cap, self.diag, self.run_id = turn, cap, diag, run
        self.line_no = 0
        self.capped = False
        self.posted = 0  # inputs the client answered (any status): the batch's look is retaken after one
        self.last_sent: send.Sent | None = None
        self.spoke: Any = lambda: False  # ADR 0081: the user said something more (the send countdown)
        self.hold_s = send_hold.HOLD_S
        self.kinds: list[str] = []
        self.last_decision: Any = None  # ADR 0081 item 7: each posted step's kind (hc.cu.settled)
        self.map_trace: dict[str, str] | None = None  # v1.25: a map action's closed facts for the steps log

    async def run(self, call: dict[str, Any]) -> CuResult:
        toolset = TOOLSET if call.get("toolset_name") == TOOLSET else None
        tool_id = str(call.get("id", ""))
        shot = self.state.shot
        if shot is None or shot.result.body.shot_id is None:
            return _err(tool_id, toolset, "Error: take a screenshot first.")
        if call.get("toolset_name") != TOOLSET and call.get("name") in map_run.NAMES:
            return await self._map(call, toolset, tool_id)
        try:
            cu = parse(call, shot.result.body.width, shot.result.body.height)
        except CuParseError as err:
            return _err(tool_id, toolset, str(err))
        if not cu.posts:
            return await self._read(cu, toolset)
        if _carries_fence(cu, (self.session.tag, *self.state.fence_tags)):
            return _err(tool_id, toolset, "Not allowed here (deny.fence_text). Stop and tell the user.")
        if self.state.steps >= self.cap:
            self.capped = True
            return _err(tool_id, toolset, "Error: the step limit for this task was reached.")
        if yield_wait.active(self.io.inbox.cu):  # ADR 0076: the user is using the Mac: post nothing more
            self.state.paused = True
            return _err(tool_id, toolset, REASONS["user_active"])
        if cu.files is not None:  # file-tools (ADR 0079): stat, gate, card, then the client does it
            filed = await files_run.run(self, cu, toolset, shot.result.body.shot_id)
            self.kinds.append(settled.OTHER if filed.is_error else settled.file_kind(cu.files.op))
            return filed
        if cu.integration is not None:  # ADR 0085: stat, gate, then the client; its answer is data to read
            self.kinds.append(settled.OTHER)
            return await integration_run.run(self, cu, toolset, shot.result.body.shot_id)
        for part, combo in _parts(cu):
            got = await self._post(part, combo, toolset, shot.result.body.shot_id)
            if got is not None:
                return got
        return CuResult(tool_id, toolset, text="done")

    async def _map(self, call: dict[str, Any], toolset: str | None, tool_id: str) -> CuResult:
        """v1.25 live map tools: `map` is a look; `press` / `type_into` post (hc.cu.map_run)."""
        if call.get("name") != "map":
            raw = call.get("input")
            data: dict[str, Any] = raw if isinstance(raw, dict) else {}
            typed = data.get("text") if isinstance(data.get("text"), str) else None
            probe = CuAction(tool_id=tool_id, name="type", text=typed)
            if typed and _carries_fence(probe, (self.session.tag, *self.state.fence_tags)):
                return _err(tool_id, toolset, "Not allowed here (deny.fence_text). Stop and tell the user.")
            if yield_wait.active(self.io.inbox.cu):
                self.state.paused = True
                return _err(tool_id, toolset, REASONS["user_active"])
        return await map_run.run(self, call, toolset)

    async def _read(self, cu: CuAction, toolset: str | None) -> CuResult:
        verb = Verb.LOOK  # docs/policy.md "Vision path": screenshot, zoom, wait, cursor_position are `look`
        denied = await self._gate_read(cu, verb)
        if denied is not None:
            return _err(cu.tool_id, toolset, denied)
        if cu.name == "wait":
            end = time.monotonic() + (cu.duration_s or 0)
            while time.monotonic() < end and not self.session.stopped:
                await asyncio.sleep(min(0.05, max(0.0, end - time.monotonic())))
            return CuResult(cu.tool_id, toolset, text="waited")
        if cu.name == "cursor_position":
            got = await self.client.screen("cursor")
            point = got.body.cursor if got is not None and got.body.cursor is not None else None
            if point is None:
                return _err(cu.tool_id, toolset, "Error: the pointer position couldn't be read.")
            return CuResult(cu.tool_id, toolset, text=f"X={point.x}, Y={point.y}")
        if cu.name == "zoom":
            zoomed, _ = await capture(self.client, self.state, "zoom", cu.region)
            if zoomed is None:
                return _err(cu.tool_id, toolset, "Error: the zoom couldn't be captured.")
            return CuResult(cu.tool_id, toolset, image=image_of(zoomed.result))
        fresh, changed = await capture(self.client, self.state)
        if fresh is None:
            why = REASONS.get(self.state.refusal or "") if self.state.refusal == "private_window" else None
            return _err(cu.tool_id, toolset, why or "Error: the screen couldn't be captured.")
        return CuResult(cu.tool_id, toolset, image=image_of(fresh.result) if changed else None,
                        text=None if changed else UNCHANGED)  # fmt: skip

    async def _gate_read(self, cu: CuAction, verb: Verb) -> str | None:
        """Read-only members still go through the gate (every action path does); a deny is fixed text."""
        app = self._front()
        action = Action(id=ActionId.new(), agent=self.session.agent, app=app, verb=verb, args={"cu": cu.name},
                        turn=self.turn, line_no=self._line())  # fmt: skip
        assert self.state.shot is not None and self.state.shot.result.body.shot_id is not None
        view = CuView(CuStep(shot_id=self.state.shot.result.body.shot_id, member=cu.name))
        done = await self.session.submit(action, cu=view)
        return _denied(done)

    def _line(self) -> int:
        self.line_no += 1
        return self.line_no

    def _front(self, bundle: str | None = None, pid: int | None = None) -> AppRef:
        ctx = self.state.shot.result.body.context if self.state.shot is not None else None
        if bundle is None and ctx is not None and ctx.bundle_id is not None:
            bundle, pid = ctx.bundle_id, ctx.pid
        if bundle is None:
            target: AppRef = self.session.target
            return target
        name = (ctx.app if ctx is not None and ctx.bundle_id == bundle and ctx.app else None) or bundle
        return AppRef(bundle_id=bundle, pid=pid, name=name[:255])

    async def _post(
        self, cu: CuAction, combo: str | None, toolset: str | None, shot_id: str
    ) -> CuResult | None:
        """One posting step; None when it was done, else the batch-halting result."""
        start = time.monotonic()
        pointer = cu.name not in NO_POINT
        point = cu.point
        if pointer and point is None:
            point = self.state.pointer
            if point is None:
                return _err(cu.tool_id, toolset, "Error: give a coordinate.")
            cu = _with_point(cu, point)
        hit = None
        front = self._front().bundle_id
        if cu.name == "open_url" and cu.text is None and not is_browser(front):
            return _err(cu.tool_id, toolset, NO_BROWSER)
        if cu.name not in OPENS:
            hit = await self.client.hit(shot_id, point if pointer else None)
            if hit is None:
                return _err(
                    cu.tool_id, toolset, "Error: the screen couldn't be read here; take a screenshot."
                )
            if hit.body.status == "refused":
                return _err(cu.tool_id, toolset, REASONS.get(hit.body.reason or "", REASONS["stale"]))
        facts = hit.body.facts if hit is not None else None
        app = (
            self._front(facts.bundle_id, facts.pid)
            if facts is not None and facts.bundle_id
            else self._front()
        )
        action, step = gate_action.build(cu, combo=combo, shot_id=shot_id,
                                         fingerprint=facts.fingerprint if facts is not None else None,
                                         agent=self.session.agent, app=app, turn=self.turn,
                                         line_no=self._line(), targeted=hit is not None,
                                         front=front)  # fmt: skip
        site = facts.site if facts is not None else None  # v1.19: read at hit time, with the element
        if pointer:
            view = CuView(step, target=target_info(facts), site=site)
        elif cu.name in ("type", "paste"):  # typing goes into the focus: the focus is the target
            view = CuView(step, target=target_info(facts) if facts is not None else None,
                          focus=target_info(facts) if facts is not None else None, site=site)  # fmt: skip
        else:
            view = CuView(step, focus=target_info(facts) if facts is not None else None, site=site)
        hit_ms = int((time.monotonic() - start) * 1000)
        got = await self.submit_step(cu, toolset, action, view, hit=hit, point=point, hit_ms=hit_ms)
        if (
            got is None
            and cu.name in ("type", "paste")
            and recipient.mismatch(view.focus, cu.text, self.session.ctx.asked.names)
        ):
            heard.taint(self.session)  # ADR 0081 H1: a typed recipient the user didn't name: cards return
        if got is None:  # done (or planned): its kind, for the loop's own end (hc.cu.settled)
            reasons = self.last_decision.reasons if self.last_decision is not None else ()
            self.kinds.append(settled.kind(cu.name, combo, view.focus, app.bundle_id, reasons))
        return got

    async def submit_step(self, cu: CuAction, toolset: str | None, action: Action, view: Any, *,
                          hit: Any = None, point: tuple[int, int] | None = None,
                          hit_ms: int = 0, wait_s: float | None = None) -> CuResult | None:  # fmt: skip
        """The gate (and its card), then the ticketed `input` and its answer; None when it was done. The
        client's answer is kept in `last_sent` (file-tools reads a `files` step's outcome from it)."""
        self.last_sent = self.last_decision = None
        gate_began = time.monotonic()
        done = await self.session.submit(action, cu=view)
        self.state.gate_ms += int((time.monotonic() - gate_began) * 1000)
        if send_hold.wants(done):  # ADR 0081: "Sending in 3... say cancel", then a fresh gate decision
            probe = point if cu.name not in NO_POINT else None
            halted = await send_hold.countdown(self, done, action.app.bundle_id, hit=hit, probe=probe,
                                               elementless=cu.integration is not None)  # fmt: skip
            if halted is not None:
                self._log(cu, done, "cancelled", None, hit_ms, 0)
                return _err(cu.tool_id, toolset, halted)
            action = dataclasses.replace(action, id=ActionId.new())
            done = await self.session.submit(action, cu=view)
        done = await self._card(action, done)
        if not isinstance(done, str):
            self.last_decision = done.decision
        if isinstance(done, str):
            return _err(cu.tool_id, toolset, done)
        denied = _denied(done, unread=hit is not None and hit.body.facts is None)
        if denied is not None:
            self._log(cu, done, "denied", None, hit_ms, 0)
            return _err(cu.tool_id, toolset, denied)
        if done.event == "held":  # a card was needed and there is no one to ask here
            self._log(cu, done, "held", None, hit_ms, 0)
            return _err(cu.tool_id, toolset, "Not done: this needs the user's OK first; stop and ask them.")
        self.state.steps += 1
        if done.event == "planned":  # Rehearsal: nothing is posted
            self._log(cu, done, "planned", None, hit_ms, 0)
            return None
        cursor = hit.body.screen if hit is not None else None
        if self.session.acts is None:  # no sender (a test rig): the ready input is never written
            return _err(cu.tool_id, toolset, "Error: not done (no client).")
        overlay = getattr(self.session.acts, "overlay", None)
        if overlay is not None:  # ADR 0076: "Atlas · Clicking" beside the cursor (fixed text only)
            overlay.state.noticed(str(self.session.agent.id), labels.label(self.session.agent.name, cu.name))
        sent = await send.deliver(self.session.acts, done, self.io.inbox.cu, cursor, wait_s)
        self.last_sent = sent
        self.posted += 1
        send_hold.spend(self.session, done, sent.status)  # re-check MEDIUM: any posted send spends
        self._log(cu, done, sent.status, sent.reason, hit_ms, sent.ms or 0, sent.stale_why)
        if sent.status == "done":
            self.state.last = cu.name
            if (unsure := unchanged.after(self.state, cu.name, done.decision, sent.changed)) is not None:
                return _err(cu.tool_id, toolset, unsure)  # ADR 0082 security pass: never a second send
            if self.state.first_action_ms is None:
                self.state.first_action_ms = int((time.monotonic() - self.state.started) * 1000)
            if point is not None:
                self.state.pointer = cu.to or point
            return None
        if sent.reason in USER_ACTIVE:
            self.state.paused = True
        if sent.reason == "stale" and self.state.last == "launch":  # our own launch came forward late
            self.state.last = cu.name
            return _err(cu.tool_id, toolset, OWN_SWITCH)
        if sent.status == "stopped":
            self.state.stopped = True
        return _err(cu.tool_id, toolset, REASONS.get(sent.reason or "", f"Error: not done ({sent.status})."))

    async def _card(self, action: Action, done: Dispatched) -> Dispatched | str:
        confirm = self.io.confirm
        if done.event != "held" or confirm is None or not confirm.wants(done, action):
            return done
        voiced = send_hold.ask_by_voice(action, done)  # Phase B seam; Phase A: None, the card
        got = voiced if voiced is not None else await confirm.resolve(action, done)
        if isinstance(got, Halted):
            self.state.stopped = True
            return "Stopped by the user."
        if isinstance(got, Declined):
            return "The user declined this action. Don't retry it."
        approved: Dispatched = got
        await yield_wait.after_approval(self.io.inbox.cu, lambda: self.session.stopped or self.state.stopped)
        return approved

    def _log(self, cu: CuAction, done: Dispatched, status: str, reason: str | None, hit_ms: int,
             act_ms: int, stale_why: str | None = None) -> None:  # fmt: skip
        log = self.diag
        if log is None or done.decision is None:
            return
        ms = {"hit": hit_ms, "act": act_ms}
        facts = dict(self.map_trace) if cu.name == "map_act" and self.map_trace is not None else None
        outcome = getattr(self.last_sent, "map", None) if facts is not None else None
        if facts is not None and outcome is not None:  # v1.25: the judged effect and its timings
            facts |= {"outcome": outcome.outcome, "effect": outcome.effect_seen, "route": outcome.route_used}
            t = outcome.timings
            ms |= {"find": t.find_ms, "check": t.check_ms, "verify": t.verify_ms}
        log.cu_step(agent=self.session.agent.id, run=self.run_id, step=self.state.steps, member=cu.name,
                    gate=done.decision.outcome.value, rules=done.decision.rule_ids, status=status,
                    reason=reason, stale_why=stale_why, ms=ms, map=facts)  # fmt: skip


def _with_point(cu: CuAction, point: tuple[int, int]) -> CuAction:
    from dataclasses import replace

    return replace(cu, point=point)


def _denied(done: Dispatched, *, unread: bool = False) -> str | None:
    """Fixed text for a denial. `unread`: the hit-test found no element (the policy's no_element row)."""
    if done.event != "denied":
        return None
    rules = done.decision.rule_ids if done.decision is not None else ()
    rule = rules[0] if rules else "gate.denied"
    if unread and rule == "deny.secure_field":
        return NO_ELEMENT
    if rule.startswith("deny.secure") or "credential" in rule:
        return REASONS["secure_field"]
    if rule == "deny.stopped" or rule.endswith("stopped"):
        return "Stopped by the user."
    return f"Not allowed here ({rule}). Do it another way, or stop and tell the user."
