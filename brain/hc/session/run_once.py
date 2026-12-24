"""One planner turn of `hc run` in Rehearsal (F030): observe, prompt, stream, parse, gate, print.
Posts nothing.

The CLI owns the listener, the client and the signals; this module owns the turn:
1. claim the target before the first decide (a conflict is a fixed message, exit 12), then
   `Session.on_input_started()` (F090: the planner's connection warms during the observe, never holding the
   turn) and F191's `session.apps.start()` (one `apps`, never awaited);
2. observe through the session's Sender with `CLI_RUN_PROFILE` (`may_observe` inside `build_observe`);
   reach not ok is a fixed line and exit 4, with no prompt built and no provider call; in Private mode
   (F042) an observation with no verified pid is exit 14, likewise before any prompt;
3. build the PlannerPrompt with the session's fence tag; the shown refs load the session's resolver;
   over_budget is only reported, never "fixed" by dropping the SCREEN fence or the system prompt (F015);
4. F066 (ADR 0054): `TurnFeed` queues each complete line at once; this loop takes them in order, one at a
   time, as the model streams on. A stream failure ends the turn after the lines that ran (exit 11);
5. parse each line (a parse error prints escaped; a prose or markup line (hc.lang.prose) is skipped with a
   `skipped` parse span and one text-free count line at turn end; the other lines still plan); the TurnId
   and every ActionId are minted by the runtime (to_action), never the model; 6. `Session.submit` each
   action: unknown refs are refused before the gate, the rest go through the one Gate one at a time; the
   dispatcher prints Rehearsal events;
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
11. F067 (ADR 0060): a failed / unverifiable / expired / busy step, a declined card or `deny.plan_stale`
   (stale_lines, between lines) is a `Retry`: the rest of the turn is dropped and the run re-plans with one
   fixed note, at most MAX_STEP_RETRIES times per step (then the `paused` line, exit 11). A declined one-tap
   card or a timed-out card pauses at once (`Progress.pauses`). A provider refusal is never re-planned.
12. F068 (docs/sprints/F068.md): the turns run in hc.session.run_loop. In Live (`task_loop.looping`) a turn
   that ends plans the next one; `say` is shown, `done` / `fail` / `ask` / `look` / `find` end the turn
   (task_loop.line_end, after the gate); the step cap (`RunSettings.max_steps`) stops a turn before its next
   input step.
Stop (F034): the session's stop flag is checked before the claim, once the observation arrives (before any
prompt or provider call), and after every wait for a line (F066), before it is parsed; a stop returns
`stopped_outcome` (exit 15; a lost client keeps exit 6). Tracked (`stop.run_tracked`), it cancels the turn.
`PlannerPrompt.user` and the task are never logged, printed or put in a span; an unexpected error prints
a fixed line (its type and message never), so nothing from them can reach crash output.
"""

import contextlib
from dataclasses import replace
from typing import Any

from hc.act.dispatcher import INPUT_VERBS, Dispatched
from hc.core.action import Verb
from hc.core.clock import Clock
from hc.core.ids import ActionId, TurnId
from hc.core.language import app_language
from hc.core.refs import AppRef
from hc.cu import loop as cu_loop
from hc.lang.actions import to_action
from hc.lang.parser import Command, ParseError, parse_line
from hc.lang.prose import is_prose
from hc.observe.table import ElementTable
from hc.prompts.planner import PlannerPrompt, build_planner_prompt
from hc.providers.base import ProviderRequest
from hc.providers.vision import VisionRefused
from hc.session import (
    bring_forward,
    diagnose,
    heard,
    observe_text,
    retarget,
    run_cost,
    run_loop,
    stale_lines,
    step_end,
    tap_fallback,
    task_loop,
    verify_step,
)
from hc.session import run_text as text
from hc.session.live_confirm import LiveConfirm
from hc.session.observe_once import Outcome, Target, fetch_observation
from hc.session.overlay_send import hide_cursor
from hc.session.replan import Progress, Retry, Stale
from hc.session.session import Session
from hc.session.session_focus import release_bounded
from hc.session.stop import stopped_outcome
from hc.session.task_loop import Again, Capped, Finish
from hc.session.turn_feed import End, TurnFeed
from hc.session.turn_parts import RunSettings, TurnIO, check_task
from hc.telemetry.timing import PromptCounts

TurnCard = LiveConfirm  # F183: the turn's confirm card (built by `hc run` only once armed Live)
__all__ = ["RunSettings", "TurnIO", "check_task", "run_turn"]
FIRST_CHUNK_TIMEOUT_S = 15.0
IDLE_TIMEOUT_S = 10.0
# chrome-task: current Claude models think adaptively by default and thinking counts toward max_tokens
# (https://platform.claude.com/docs/en/build-with-claude/thinking/adaptive, checked 2026-12-22), so 1024 could
# end a turn as cut off with no action written. The answer stays a few lines; this is room for thinking.
# The Anthropic adapter's own cap (AnthropicConfig.max_tokens_cap, default 8192) still applies.
MAX_OUTPUT_TOKENS = 8192


class _NoSpans:
    def span(self, **_: object) -> None:
        return None


def _ms(clock: Clock, start_ns: int) -> float:
    return max(0, clock.monotonic_ns() - start_ns) / 1e6


def _target(session: Session) -> Target:
    return Target(name=session.target.name, bundle_id=session.target.bundle_id)


def _stopped(session: Session) -> Outcome:
    return stopped_outcome(session.stop_switch.source)


async def run_turn(session: Session, task: str, io: TurnIO, settings: RunSettings) -> Outcome:
    if session.stopped:
        return _stopped(session)
    refused = session.claim_target()
    if refused is not None:
        return refused
    heard.begin(
        session, task, getattr(settings, "asked_reader", None)
    )  # ADR 0081: the user's own words -> asked
    try:
        await hide_cursor(session.acts, str(session.agent.id))  # F069 R2.12: its panel exists, hidden
        session.focus.new_task()
        session.focus.card_hooks(  # F053 L5b: a card ends the hold first; its Yes brings the app back, gated
            release=lambda: release_bounded(session.focus, session.acts, out=io.out, clock=io.clock,
                                            timing=io.timing),
            rebring=lambda refuse=False: bring_forward.rebring(session, io, _target(session),
                                                               refuse=refuse))  # fmt: skip
        session.on_input_started(io.timing)
        if session.apps is not None:  # F191: one `apps`, never awaited (no wait before the first observe)
            await session.apps.start()
        if settings.acting == "vision" and settings.cu_provider is not None and session.private_app is None:
            got: Outcome = await cu_loop.run(session, task, io, settings)  # vision-core (ADR 0073)
            return got  # Private mode keeps the AX path
        return await run_loop.turns(session, task, io, settings, _turn)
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
                session.release_claims()  # F193 D11: every app this task claimed


async def _turn(
    session: Session,
    task: str,
    io: TurnIO,
    settings: RunSettings,
    *,
    notes: tuple[str, ...] = (),
    progress: Progress | None = None,
) -> (
    Outcome | Stale | Retry | retarget.Move | retarget.Same | retarget.GaveUpLaunch | Again | Finish | Capped
):
    progress = progress if progress is not None else Progress()
    session.steps.baseline = None  # F067: set from this turn's own observation below
    target = Target(name=session.target.name, bundle_id=session.target.bundle_id)
    tag = text.who(session.agent.name, target.name)
    got = await fetch_observation(session.sender(io.send), target, io.inbox, io.lost, labels=session.labels,
                                  clock=io.clock, timing=io.timing, grace_s=settings.reply_grace_s,
                                  agent=session.agent, floor=io.floor)  # fmt: skip
    if progress.moving is not None:  # F193 D3a/D10: the new app's first look (a cold launch settles)
        got = await retarget.arrived(session, io, progress, got, _reobserver(session, target, io, settings,
                                                                             turn=True))  # fmt: skip
    if isinstance(got, Outcome):
        return got
    if session.stopped:  # stopped while the observation was on its way: no prompt, no provider call
        return _stopped(session)
    observation, observe_ms = got
    body = observation.body
    if body.reach in bring_forward.REACHABLE:  # F053 + reach-any: one gated, disclosed bring-forward per app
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
    loop = task_loop.looping(session, settings)  # F068: Live only (set by begin_turn)
    session.steps.observe = _reobserver(session, target, io, settings)
    session.steps.baseline = stale_lines.Baseline.of(body)  # F067: after any bring-forward
    io.out(text.observed(tag, len(table.rows), len(prompt.shown_refs)))
    if app_language(body.app_language) is None:
        io.out(text.language_unknown(target.name))
    if prompt.over_budget:
        io.err(f"{tag} {text.OVER_BUDGET}")
    app = AppRef(bundle_id=target.bundle_id, pid=pid, name=target.name)
    turn = TurnId.new()  # minted here, never parsed from model output (F045)
    feed = _feed(session, settings, io, prompt, app, turn, prompt_ms)
    step = ran = skips = errors = 0
    held: Any = None  # reach-any: the next line, taken early to see whether it is another launch
    stop: (
        Outcome
        | Stale
        | Retry
        | retarget.Move
        | retarget.Same
        | retarget.GaveUpLaunch
        | Again
        | Finish
        | Capped
        | None
    ) = None
    try:  # F066: each complete line runs as it arrives, in order, one at a time; the stream goes on meanwhile
        while True:
            line, held = (held if held is not None else await feed.next()), None
            if session.stopped:  # after every wait for a line, before it is parsed: nothing after the stop
                return _stopped(session)
            if isinstance(line, End):
                break
            start = io.clock.monotonic_ns()
            parsed = parse_line(line.text, line.line_no)
            action = None
            if isinstance(parsed, Command):
                action = to_action(parsed, agent=session.agent, app=app, turn=turn)
            skipped = isinstance(parsed, ParseError) and is_prose(line.text)
            _parse_span(io, session, turn, app, action, parsed, start, skipped=skipped)
            if skipped:  # prose or markup between the actions: never runs, never ends the turn, never printed
                skips += 1
                continue
            if isinstance(parsed, ParseError):
                errors += 1
                io.out(text.parse_error(tag, line.line_no, parsed.message, parsed.excerpt))
            elif action is not None:
                if action.verb in INPUT_VERBS and progress.steps >= settings.max_steps:
                    stop = Capped()  # F068: the cap stops the turn before its next step
                    break
                gave_up = retarget.failed_before(  # chrome-task: no identical relaunch
                    session, progress, action
                ) or tap_fallback.blocked_retry(session, action, step + 1)  # pointer-click: no identical tap
                if gave_up is not None:
                    stop = gave_up
                    break
                progress.steps += action.verb in INPUT_VERBS
                step += action.verb in INPUT_VERBS
                ran += 1
                done = await session.submit(action)
                await verify_step.settle(session, io, action, done)  # F061: a held decision isn't sent: no-op
                if io.confirm is not None and io.confirm.wants(done, action):
                    after = await step_end.after_card(session, io, io.confirm, tag, action, done, step)
                    if not isinstance(after, Dispatched):
                        stop = after
                        break
                    done = after
                stale_lines.mark(session, done)
                diagnose.step(session, progress, action, done, step)  # web-act: the trail and the steps log
                progress.verified += done.status == "verified"
                if retarget.is_work(action, done):  # F193 D4a: real work resets the bounce window
                    progress.worked(session.target.bundle_id)
                stop = step_end.ended(session, io, tag, done, step, action, pending=feed.pending)
                if stop is None and loop:  # F068: say is shown; done / fail / ask / look / find end the turn
                    stop = task_loop.line_end(io, tag, action, done)
                if isinstance(stop, retarget.Move | retarget.Same) and action.verb is Verb.LAUNCH:
                    held = await _next_launch(session, io, tag, feed)
                    if held is not None:  # "open Chrome and Granola": each launch runs, the last one moves
                        stop = None
                        continue
                if stop is not None:
                    break
    finally:  # every way out: the reader cancelled, the provider closed, the turn closed, priced once
        await feed.aclose()
    if skips:  # one fixed count line, never the skipped text
        io.out(text.skipped_lines(tag, skips))
    if isinstance(stop, Stale | Retry) and feed.end is End.REFUSED and not session.stopped:
        return _stream_failed(session, io, tag, End.REFUSED, turn, ran)  # F066 L2: never re-planned
    if isinstance(stop, Again | Finish) and not session.stopped:  # F068: the turn's cost line, as at its end
        session.flush_costs()
        run_cost.print_line(session, tag, io.clock, io.out, io.err)
    if isinstance(stop, Again):  # web-act: what the turn ran, for the no-progress check
        stop = Again(ran, skips + errors)
    if stop is not None or not isinstance(line, End):
        return stop or Outcome(text.EXIT_TURN)  # a line is only left here with a stop set
    if line is not End.OK:
        return _stream_failed(session, io, tag, line, turn, ran)
    model_ms = feed.model_ms()  # request -> stream end (Rev 2 R10), never the acts after it
    io.out(text.timing(tag, observe_ms, prompt_ms, model_ms, brought=session.focus.count.total()))
    session.flush_costs()  # F151: the decisions of this turn are in the printed estimate
    run_cost.print_line(session, tag, io.clock, io.out, io.err)
    return Again(ran, skips + errors) if loop else Outcome(text.EXIT_OK)  # F068: in Live the task goes on


async def _next_launch(session: Session, io: TurnIO, tag: str, feed: TurnFeed) -> Any:
    """reach-any: after an allowed launch, the turn's next line when it is another launch (one utterance
    naming several apps opens each in turn; the task follows the last); otherwise None, and the lines left
    (that one included) are counted as not run (F192 D9's line)."""
    after = await feed.next()
    if session.stopped or isinstance(after, End):
        return None
    parsed = parse_line(after.text, after.line_no)
    if isinstance(parsed, Command) and parsed.verb is Verb.LAUNCH:
        return after
    io.out(text.launch_dropped(tag, feed.pending() + 1))
    return None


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
                start: int, *, skipped: bool = False) -> None:  # fmt: skip
    """F066: one `parse` span per content line: ids, the time it took and ok/error/skipped (a prose or markup
    line, hc.lang.prose: the quiet count); its ts marks the take."""
    if io.timing is None:
        return
    outcome = "skipped" if skipped else "error" if isinstance(parsed, ParseError) else "ok"
    with contextlib.suppress(Exception):
        io.timing.span(agent=session.agent.id, span="parse", ms=_ms(io.clock, start), turn=turn,
                       action=None if action is None else action.id, app=app.bundle_id,
                       outcome=outcome)  # fmt: skip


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
