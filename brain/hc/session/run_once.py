"""One planner turn of `hc run` in Rehearsal (F030): observe, prompt, stream, parse, gate, print.
Posts nothing.

The CLI owns the listener, the client and the signals; this module owns the turn:
1. claim the target before the first decide (a conflict is a fixed message, exit 12), then
   `Session.on_input_started()`: the task arrives whole, so the planner's connection warms during the
   observe (F090; a warm never fails or holds the turn);
2. observe through the session's Sender with `CLI_RUN_PROFILE` (`may_observe` inside `build_observe`);
   reach not ok is a fixed line and exit 4, with no prompt built and no provider call; in Private mode
   (F042) an observation with no verified pid is exit 14, likewise before any prompt;
3. build the PlannerPrompt with the session's fence tag; the shown refs load the session's resolver.
   over_budget is only reported, never "fixed" by dropping the SCREEN fence or moving text into the
   system prompt (F015);
4. F066 (ADR 0054): `TurnFeed` queues each complete line at once; this loop takes them in order, one at a
   time, as the model streams on. A stream failure ends the turn after the lines that ran (exit 11);
5. parse each line (a parse error prints escaped; the other lines still plan); the runtime mints the TurnId
   and every ActionId (to_action), never the model; 6. `Session.submit` each action: unknown refs are refused
   before the gate, the rest go through the one Gate one at a time; the dispatcher prints Rehearsal events;
7. release the claim, also on error, stop or cancel;
8. F116: every turn that asked the model is priced once (session.run_cost.record, through the feed,
   also when discarded, cancelled, stopped or abandoned); the running session estimate is printed after the
   timing line, or after the discard line of a discarded turn, never on cancel/stop or an internal error.
   F151: the session books its decisions-model calls (`Session.flush_costs`) right before that line.
9. F183: with `TurnIO.confirm` (armed Live `hc run` only), a `held` Live confirm decision gets the card
   (hc.session.live_confirm). Anything but a confirmed act that was sent ends the turn: a decline prints its
   fixed `declined:` line (exit 11, no cost line), a stop is the stop outcome, a re-check refusal prints its
   line (exit 11).
10. F050/F051 (ADR 0038): in armed Live every act step observes afresh before the gate (session.step_check),
   as a step observe through `_reobserver`. A step that isn't reachable ends with the reach line, exit 4 (the
   client's own `unreachable` too, with a fixed line); a stale step (the client's `stale` or the brain's
   `deny.stale_target`) drops the rest of the turn and re-plans from a fresh observation, at most
   MAX_STALE_REPLANS times per run, with a fixed integers-only note (session.replan). Every observe of the
   run shares one `GenFloor` (TurnIO.floor): a late or duplicated observation never answers a later request.
   The timing line prints once per planner turn that runs to its end; the cost line once per run.
Stop (F034): the session's stop flag is checked before the claim, once the observation arrives (before any
prompt or provider call), and after every wait for a line (F066), before it is parsed; a stop returns
`stopped_outcome` (exit 15; a lost client keeps exit 6). Tracked (`stop.run_tracked`), it cancels the turn.
`PlannerPrompt.user` and the task are never logged, printed or put in a span; an unexpected error prints
a fixed line (its type and message never), so nothing from them can reach crash output.
"""

import asyncio
import contextlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from hc.act.dispatcher import INPUT_VERBS, Dispatched
from hc.core.clock import Clock
from hc.core.ids import ActionId, TurnId
from hc.core.language import app_language
from hc.core.refs import AppRef
from hc.core.spans import SpanRecorder
from hc.lang.actions import to_action
from hc.lang.parser import Command, ParseError, parse_line
from hc.observe.table import ElementTable
from hc.prompts.planner import PLANNER_BUDGET_TOKENS, TASK_MAX, PlannerPrompt, build_planner_prompt
from hc.providers.base import ProviderRequest
from hc.providers.vision import VisionRefused
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED, STALE_TARGET, UNREACHABLE
from hc.session import bring_forward, observe_text, run_cost, verify_step
from hc.session import run_text as text
from hc.session.live_confirm import Declined, Halted, LiveConfirm
from hc.session.observe_once import REPLY_GRACE_S, GenFloor, Inbox, Outcome, Target, fetch_observation
from hc.session.overlay_send import hide_cursor
from hc.session.replan import MAX_STALE_REPLANS, Progress, Stale, note
from hc.session.session import Session
from hc.session.session_focus import release_bounded
from hc.session.stop import stopped_outcome
from hc.session.turn_feed import End, TurnFeed
from hc.telemetry.timing import PromptCounts

TurnCard = LiveConfirm  # F183: the turn's confirm card (built by `hc run` only once armed Live)
FIRST_CHUNK_TIMEOUT_S = 15.0
IDLE_TIMEOUT_S = 10.0
MAX_OUTPUT_TOKENS = 1024


@dataclass(kw_only=True)
class RunSettings:
    """The session config of one run. `provider`/`model` are set only by tests (a FakeProvider); the CLI
    leaves them None and the planner comes from routing.toml (hc.session.planner_route)."""

    provider: Any = None
    model: str | None = None
    budget_tokens: int = PLANNER_BUDGET_TOKENS
    reply_grace_s: float = REPLY_GRACE_S
    custom_host: bool = False  # F116: from the planner route; a custom host is never priced
    decisions_provider: Any = None  # F092: tests only (a FakeProvider for the decisions job), like `provider`
    decisions_model: str | None = None


@dataclass(kw_only=True)
class TurnIO:
    send: Callable[[Any], Any]
    inbox: Inbox
    lost: asyncio.Event
    clock: Clock
    timing: SpanRecorder | None
    out: Callable[[str], None]
    err: Callable[[str], None]
    confirm: LiveConfirm | None = None  # F183: armed Live `hc run` only
    floor: GenFloor = field(default_factory=GenFloor)  # F050/F051 § 11.1: every observe of this run


class _NoSpans:
    def span(self, **_: object) -> None:
        return None


def check_task(task: str) -> Outcome | None:
    """A task over its raw cap is refused (exit 2), never silently cut (F015 note)."""
    if not task.strip():
        return Outcome(text.EXIT_USAGE, stderr=text.TASK_EMPTY)
    if len(task) > TASK_MAX:
        return Outcome(text.EXIT_USAGE, stderr=text.task_too_long(TASK_MAX))
    return None


def _ms(clock: Clock, start_ns: int) -> float:
    return max(0, clock.monotonic_ns() - start_ns) / 1e6


def _stopped(session: Session) -> Outcome:
    return stopped_outcome(session.stop_switch.source)


async def run_turn(session: Session, task: str, io: TurnIO, settings: RunSettings) -> Outcome:
    if session.stopped:
        return _stopped(session)
    refused = session.claim_target()
    if refused is not None:
        return refused
    try:
        await hide_cursor(session.acts, str(session.agent.id))  # F069 R2.12: its panel exists, hidden
        session.focus.new_task()
        target = Target(name=session.target.name, bundle_id=session.target.bundle_id)
        session.focus.card_hooks(  # F053 L5b: a card ends the hold first; its Yes brings the app back, gated
            release=lambda: release_bounded(session.focus, session.acts, out=io.out, clock=io.clock,
                                            timing=io.timing),
            rebring=lambda refuse=False: bring_forward.rebring(session, io, target,
                                                               refuse=refuse))  # fmt: skip
        session.on_input_started(io.timing)
        return await _turns(session, task, io, settings)
    except VisionRefused as err:  # F089: nothing was sent or planned; its fixed line, exit 16
        return text.vision_refused(err)
    except Exception:
        io.err(text.INTERNAL)  # never the exception's text: it could hold the prompt or screen text
        return Outcome(text.EXIT_TURN)
    finally:
        try:  # F069 R2.14: the cursor goes first, at most 100 ms, also when cancelled
            await hide_cursor(session.acts, str(session.agent.id))
        finally:  # F053: home comes back at every turn end, before the run disarms; bounded, survives cancel
            try:
                if session.replaced:  # F185 Rev 2 R3: the client's task_cancel owns the hold; no bring_back
                    session.focus.hold = None
                else:
                    await release_bounded(session.focus, session.acts, out=io.out, clock=io.clock,
                                          timing=io.timing)  # fmt: skip
            finally:
                session.end_turn()
                session.release_target()


async def _turns(session: Session, task: str, io: TurnIO, settings: RunSettings) -> Outcome:
    """F050: planner turns until one ends other than stale; at most MAX_STALE_REPLANS re-plans."""
    progress = Progress()
    notes: tuple[str, ...] = ()
    tag = text.who(session.agent.name, session.target.name)
    session.outcomes.begin_run()
    try:
        while True:
            got = await _turn(session, task, io, settings, notes=notes, progress=progress)
            if not isinstance(got, Stale):
                return got
            if progress.replans >= MAX_STALE_REPLANS:
                io.err(f"{tag} {text.REPLAN_CAP}")
                return Outcome(text.EXIT_TURN)
            session.end_turn()  # nothing of the stale turn (tickets, outbox, resolver, barrier) goes on
            if session.stopped:
                return _stopped(session)
            progress.replans += 1
            io.err(f"{tag} {text.replanning(got.step, progress.replans)}")
            notes = (note(got.step, progress.verified),)
    finally:  # F061: one summary per run, on every return path (cancel and internal error included)
        verify_step.run_summary(session, io, tag)


async def _turn(
    session: Session,
    task: str,
    io: TurnIO,
    settings: RunSettings,
    *,
    notes: tuple[str, ...] = (),
    progress: Progress | None = None,
) -> Outcome | Stale:
    progress = progress if progress is not None else Progress()
    target = Target(name=session.target.name, bundle_id=session.target.bundle_id)
    tag = text.who(session.agent.name, target.name)
    got = await fetch_observation(session.sender(io.send), target, io.inbox, io.lost, labels=session.labels,
                                  clock=io.clock, timing=io.timing, grace_s=settings.reply_grace_s,
                                  agent=session.agent, floor=io.floor)  # fmt: skip
    if isinstance(got, Outcome):
        return got
    if session.stopped:  # stopped while the observation was on its way: no prompt, no provider call
        return _stopped(session)
    observation, observe_ms = got
    body = observation.body
    if body.reach == "off_stage":  # F053: one gated, disclosed bring-forward per task, then a fresh look
        reobserve = _reobserver(session, target, io, settings)
        fresh = _reobserver(session, target, io, settings, turn=True)
        got = await bring_forward.step(session, io, body, target, reobserve=reobserve, fresh=fresh)
        if isinstance(got, Outcome):
            return got
        observation, observe_ms = got
        body = observation.body
    if body.reach != "ok":
        return Outcome(observe_text.EXIT_UNREACHABLE, stderr=observe_text.reach_line(body.reach, target.name))
    pid = _pid(body.app.pid)
    if session.private_app is not None and pid is None:  # S-13: an unverified process is never used (F042)
        return Outcome(observe_text.EXIT_PRIVATE, stderr=observe_text.private_unverified(target.name))
    table = replace(ElementTable.from_observation(body), app_name=target.name)
    start = io.clock.monotonic_ns()
    prompt = build_planner_prompt(
        task=task, table=table, tag=session.tag, notes=notes, budget_tokens=settings.budget_tokens
    )
    prompt_ms = _ms(io.clock, start)
    session.begin_turn(table, prompt.shown_refs, pid=pid, language=body.app_language)
    session.steps.observe = _reobserver(session, target, io, settings)
    io.out(text.observed(tag, len(table.rows), len(prompt.shown_refs)))
    if app_language(body.app_language) is None:
        io.out(text.language_unknown(target.name))
    if prompt.over_budget:
        io.err(f"{tag} {text.OVER_BUDGET}")
    app = AppRef(bundle_id=target.bundle_id, pid=pid, name=target.name)
    turn = TurnId.new()  # minted here, never parsed from model output (F045)
    feed = _feed(session, settings, io, prompt, app, turn, prompt_ms)
    step = ran = 0
    try:  # F066: each complete line runs as it arrives, in order, one at a time; the stream goes on meanwhile
        while True:
            line = await feed.next()
            if session.stopped:  # after every wait for a line, before it is parsed: nothing after the stop
                return _stopped(session)
            if isinstance(line, End):
                break
            start = io.clock.monotonic_ns()
            parsed = parse_line(line.text, line.line_no)
            action = None
            if isinstance(parsed, Command):
                action = to_action(parsed, agent=session.agent, app=app, turn=turn)
            _parse_span(io, session, turn, app, action, parsed, start)
            if isinstance(parsed, ParseError):
                io.out(text.parse_error(tag, line.line_no, parsed.message, parsed.excerpt))
            elif action is not None:
                step += action.verb in INPUT_VERBS
                ran += 1
                done = await session.submit(action)
                await verify_step.settle(session, io, action, done)  # F061: a held decision isn't sent: no-op
                if io.confirm is not None and io.confirm.wants(done, action):
                    after = await _after_card(session, io, io.confirm, tag, action, done, step)
                    if not isinstance(after, Dispatched):
                        return after
                    done = after
                progress.verified += done.status == "verified"
                ended = _ended(session, io, tag, done, step)
                if ended is not None:
                    return ended
    finally:  # every way out: the reader cancelled, the provider closed, the turn closed, priced once
        await feed.aclose()
    if line is not End.OK:
        return _stream_failed(session, io, tag, line, turn, ran)
    model_ms = feed.model_ms()  # request -> stream end (Rev 2 R10), never the acts after it
    io.out(text.timing(tag, observe_ms, prompt_ms, model_ms, brought=session.focus.count.total()))
    session.flush_costs()  # F151: the decisions of this turn are in the printed estimate
    run_cost.print_line(session, tag, io.clock, io.out, io.err)
    return Outcome(text.EXIT_OK)


_PRINTED_ENDS = (End.PROVIDER, End.TRUNCATED, End.STREAM, End.REFUSED, End.INTERNAL)


def _stream_failed(session: Session, io: TurnIO, tag: str, end: End, turn: TurnId, ran: int) -> Outcome:
    """F066: the stream failed after `ran` lines ran: its fixed line (and, once lines ran or the provider
    refused, a `turn_end` record of ids, the closed kind and the count), exit 11, then the cost line."""
    if end not in _PRINTED_ENDS or (end is End.INTERNAL and ran == 0):  # run_turn's fixed line; never CLOSED
        raise RuntimeError("the planner stream's reader failed")
    io.err(f"{tag} {text.ended_after(end.value, ran)}")
    if ran or end is End.REFUSED:
        io.out(text.turn_end_record(str(session.agent.id), str(turn), end.value, ran))
    session.flush_costs()
    run_cost.print_line(session, tag, io.clock, io.out, io.err)
    return Outcome(text.EXIT_TURN)


def _parse_span(io: TurnIO, session: Session, turn: TurnId, app: AppRef, action: Any, parsed: object,
                start: int) -> None:  # fmt: skip
    """F066: one `parse` span per content line: ids, the time it took and ok/error; its ts marks the take."""
    if io.timing is None:
        return
    with contextlib.suppress(Exception):
        io.timing.span(agent=session.agent.id, span="parse", ms=_ms(io.clock, start), turn=turn,
                       action=None if action is None else action.id, app=app.bundle_id,
                       outcome="error" if isinstance(parsed, ParseError) else "ok")  # fmt: skip


def _ended(session: Session, io: TurnIO, tag: str, done: Dispatched, step: int) -> Outcome | Stale | None:
    """After one submitted action: None (the turn goes on), the run's outcome, or Stale (re-plan)."""
    if done.status not in (None, "verified"):  # F049: the result line is printed; the rest is stale
        if session.stopped:
            return _stopped(session)
        if done.status == "refused" and done.reason == "stale":
            return Stale(step)  # F050: the client's re-verify found the target changed
        if done.status == "refused" and done.reason == "unreachable":  # F051: the client's own pre-act check
            return Outcome(observe_text.EXIT_UNREACHABLE, stderr=text.client_unreachable(session.target.name))
        return Outcome(text.EXIT_TURN)
    return None if session.replan is None else _refused_step(session, io, tag, step)


def _refused_step(session: Session, io: TurnIO, tag: str, step: int) -> Outcome | Stale:
    """The step check (or F179's re-check) refused: re-plan, unreachable, a lost client, or exit 11."""
    rule = session.replan
    if rule == STALE_TARGET:
        return Stale(step)
    if rule == UNREACHABLE and session.unreachable is not None:
        return Outcome(observe_text.EXIT_UNREACHABLE,
                       stderr=observe_text.reach_line(session.unreachable, session.target.name))  # fmt: skip
    if rule == RECHECK_FAILED and io.lost.is_set():  # the client went away mid-step (§ 11.5): exit 6
        return Outcome(observe_text.EXIT_NO_OBSERVATION, stderr=observe_text.DISCONNECTED, lost=True)
    if rule == FOCUS_MOVED:
        io.err(f"{tag} {text.FOCUS_MOVED}")
    else:  # the barrier stays set after a failed re-check: it tells a wait's re-check from a plain step's
        io.err(f"{tag} {text.RECHECK_FAILED if session.barrier.waited else text.STEP_RECHECK_FAILED}")
    return Outcome(text.EXIT_TURN)


async def _after_card(session: Session, io: TurnIO, confirm: LiveConfirm, tag: str, action: Any,
                     done: Dispatched, step: int) -> Dispatched | Outcome | Stale:  # fmt: skip
    """F183: the card, then the confirmed path; only a confirmed act that went out lets the turn go on."""
    got = await confirm.resolve(action, done)
    await verify_step.settle(session, io, action, got)  # F061 Rev 2 § 11.3: a sent act, before any return
    if isinstance(got, Halted) or session.stopped:
        return _stopped(session)
    if isinstance(got, Declined):
        io.out(text.declined(tag, got.reason.value))
        io.out(_declined_record(action, done, got))
        return Outcome(text.EXIT_TURN)
    if got.event == "ready":  # sent (F049's sender makes an unsent act `denied`); its status decides next
        return got
    if session.replan is not None:  # F179 (c): the re-check after the card refused
        return _refused_step(session, io, tag, step)
    return Outcome(text.EXIT_TURN)


def _declined_record(action: Any, done: Dispatched, got: Declined) -> str:
    decision = done.decision
    record = {"event": "declined", "action_id": str(action.id), "agent": str(action.agent.id),
              "decision_id": None if decision is None else decision.decision_id,
              "reason": got.reason.value}  # fmt: skip
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _reobserver(session: Session, target: Target, io: TurnIO, settings: RunSettings, *,
                turn: bool = False) -> Any:  # fmt: skip
    """F050/F051 + F179 (c): one fresh step observation, through the session's Sender (build_observe), on the
    run's gen floor; its `observe` span names the action. `turn` (F053): a turn observation instead (the
    client records it for the turn), returned whole: `(Observation, ms)` or the fixed Outcome."""

    async def reobserve(action: ActionId | None = None) -> Any:
        got = await fetch_observation(session.sender(io.send), target, io.inbox, io.lost,
                                      labels=session.labels, clock=io.clock, timing=io.timing,
                                      grace_s=settings.reply_grace_s, agent=session.agent, floor=io.floor,
                                      step=not turn, action=action)  # fmt: skip
        if turn:
            return got
        return None if isinstance(got, Outcome) else got[0].body

    return reobserve


def _pid(pid: int | None) -> int | None:
    return pid if type(pid) is int and 1 <= pid <= 2147483647 else None


def _feed(session: Session, settings: RunSettings, io: TurnIO, prompt: PlannerPrompt, app: AppRef,
          turn: TurnId, prompt_ms: float) -> TurnFeed:  # fmt: skip
    """F066: the turn's reader, started: the request, the ledger and a cost callable, never the Session."""
    request = ProviderRequest(agent=session.agent.id, turn=turn, app=app, model=settings.model or "",
                              system=prompt.system, prompt=prompt.user,
                              max_output_tokens=MAX_OUTPUT_TOKENS)  # fmt: skip
    counts = PromptCounts(chars=prompt.chars, est_tokens=prompt.est_tokens, trimmed_rows=prompt.trimmed_rows,
                          ms=prompt_ms)  # fmt: skip
    call = run_cost.Call(provider=str(getattr(settings.provider, "name", "")), model=request.model,
                         custom_host=settings.custom_host, app=app, turn=turn,
                         est_tokens=prompt.est_tokens)  # fmt: skip
    timing = io.timing or _NoSpans()
    feed = TurnFeed(settings.provider, request, ledger=session.ledger, clock=io.clock, timing=timing,
                    record=lambda tally: run_cost.record(session, call, tally, timing, io.clock),
                    counts=counts, first_chunk_timeout_s=FIRST_CHUNK_TIMEOUT_S,
                    idle_timeout_s=IDLE_TIMEOUT_S)  # fmt: skip
    feed.start()
    return feed
