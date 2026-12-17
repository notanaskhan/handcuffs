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
4. stream the turn (`stream_turn` with the prompt counts, F098) and buffer it whole (B-14 deviation: F066
   streams dispatch). A ProviderError, a truncated answer, TurnAborted or LineConflict discards the whole
   turn with a fixed line, exit 11: partial turns are never dispatched (F085 decision);
5. parse each line (a parse error prints escaped, with agent and app; the other lines still plan); the
   runtime mints the TurnId and every ActionId (to_action), never the model;
6. `Session.submit` each action: unknown refs are refused before the gate, the rest go through the one
   Gate one at a time, and the dispatcher prints Rehearsal events;
7. release the claim, also on error, stop or cancel;
8. F116: every turn that asked the model is priced once (session.run_cost.record, from `_collect`'s
   `finally`, also when discarded, cancelled or stopped); the running session estimate is printed after the
   timing line, or after the discard line of a discarded turn, never on cancel/stop or an internal error.
   F151: the session books its decisions-model calls (`Session.flush_costs`) right before that line.
9. F183: with `TurnIO.confirm` (armed Live `hc run` only), a `held` Live confirm decision gets the card
   (hc.session.live_confirm). Anything but a confirmed act that was sent ends the turn: a decline prints its
   fixed `declined:` line (exit 11, no cost line), a stop is the stop outcome, a re-check refusal prints its
   line (exit 11).
Stop (F034): the session's stop flag is checked before the claim, once the observation arrives (before any
prompt or provider call), when the stream ends and before every line; a stop returns `stopped_outcome`
(exit 15; a lost client keeps exit 6). When the turn runs tracked (`hc.session.stop.run_tracked`), the
stop also cancels it.
`PlannerPrompt.user` and the task are never logged, printed or put in a span; an unexpected error prints
a fixed line (its type and message never), so nothing from them can reach crash output.
"""

import asyncio
import contextlib
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.core.clock import Clock
from hc.core.ids import TurnId
from hc.core.language import app_language
from hc.core.refs import AppRef
from hc.core.spans import SpanRecorder
from hc.lang.actions import to_action
from hc.lang.dedupe import NumberedLine, TurnAborted, TurnStream
from hc.lang.parser import Command, ParseError, parse_line
from hc.observe.table import ElementTable
from hc.prompts.planner import PLANNER_BUDGET_TOKENS, TASK_MAX, PlannerPrompt, build_planner_prompt
from hc.providers.base import ProviderError, ProviderRequest
from hc.providers.run import stream_turn
from hc.providers.vision import VisionRefused
from hc.safety.focus_moved import FOCUS_MOVED
from hc.session import observe_text, run_cost
from hc.session import run_text as text
from hc.session.live_confirm import Declined, Halted, LiveConfirm
from hc.session.observe_once import REPLY_GRACE_S, Inbox, Outcome, Target, fetch_observation
from hc.session.refocus import Reobserve
from hc.session.session import Session
from hc.session.stop import stopped_outcome
from hc.telemetry.timing import PromptCounts
from hc.wire.observe import ObservationBody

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
        session.on_input_started(io.timing)
        return await _turn(session, task, io, settings)
    except VisionRefused as err:  # F089: nothing was sent or planned; its fixed line, exit 16
        return text.vision_refused(err)
    except Exception:
        io.err(text.INTERNAL)  # never the exception's text: it could hold the prompt or screen text
        return Outcome(text.EXIT_TURN)
    finally:
        session.end_turn()
        session.release_target()


async def _turn(session: Session, task: str, io: TurnIO, settings: RunSettings) -> Outcome:
    target = Target(name=session.target.name, bundle_id=session.target.bundle_id)
    tag = text.who(session.agent.name, target.name)
    got = await fetch_observation(session.sender(io.send), target, io.inbox, io.lost, labels=session.labels,
                                  clock=io.clock, timing=io.timing,
                                  grace_s=settings.reply_grace_s, agent=session.agent)  # fmt: skip
    if isinstance(got, Outcome):
        return got
    if session.stopped:  # stopped while the observation was on its way: no prompt, no provider call
        return _stopped(session)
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
        task=task, table=table, tag=session.tag, budget_tokens=settings.budget_tokens
    )
    prompt_ms = _ms(io.clock, start)
    session.begin_turn(table, prompt.shown_refs, pid=pid, language=body.app_language)
    session.barrier.reobserve = _reobserver(session, target, io, settings)
    io.out(text.observed(tag, len(table.rows), len(prompt.shown_refs)))
    if app_language(body.app_language) is None:
        io.out(text.language_unknown(target.name))
    if prompt.over_budget:
        io.err(f"{tag} {text.OVER_BUDGET}")
    app = AppRef(bundle_id=target.bundle_id, pid=pid, name=target.name)
    turn = TurnId.new()  # minted here, never parsed from model output (F045)
    start = io.clock.monotonic_ns()
    lines = await _collect(session, settings, io, prompt, app, turn, prompt_ms)
    model_ms = _ms(io.clock, start)
    if session.stopped:  # stopped while the planner streamed: the turn ends here, whatever it held
        return _stopped(session)
    if isinstance(lines, str):
        io.err(f"{tag} {lines}")
        session.flush_costs()
        run_cost.print_line(session, tag, io.clock, io.out, io.err)
        return Outcome(text.EXIT_TURN)
    for line in lines:
        if session.stopped:  # checked before every queued line: nothing after the stop is parsed or submitted
            return _stopped(session)
        parsed = parse_line(line.text, line.line_no)
        if isinstance(parsed, ParseError):
            io.out(text.parse_error(tag, line.line_no, parsed.message, parsed.excerpt))
        elif isinstance(parsed, Command):
            action = to_action(parsed, agent=session.agent, app=app, turn=turn)
            done = await session.submit(action)
            if io.confirm is not None and io.confirm.wants(done, action):
                after = await _after_card(session, io, io.confirm, tag, action, done)
                if isinstance(after, Outcome):
                    return after
                done = after
            if done.status not in (None, "verified"):  # F049: the result line is printed; the rest is stale
                return _stopped(session) if session.stopped else Outcome(text.EXIT_TURN)
            if session.replan is not None:  # F179 (c): the app changed during a wait; the rest is stale
                io.err(f"{tag} {text.FOCUS_MOVED if session.replan == FOCUS_MOVED else text.RECHECK_FAILED}")
                return Outcome(text.EXIT_TURN)
    io.out(text.timing(tag, observe_ms, prompt_ms, model_ms))
    session.flush_costs()  # F151: the decisions of this turn are in the printed estimate
    run_cost.print_line(session, tag, io.clock, io.out, io.err)
    return Outcome(text.EXIT_OK)


async def _after_card(session: Session, io: TurnIO, confirm: LiveConfirm, tag: str, action: Any,
                     done: Dispatched) -> Dispatched | Outcome:  # fmt: skip
    """F183: the card, then the confirmed path; only a confirmed act that went out lets the turn go on."""
    got = await confirm.resolve(action, done)
    if isinstance(got, Halted) or session.stopped:
        return _stopped(session)
    if isinstance(got, Declined):
        io.out(text.declined(tag, got.reason.value))
        io.out(_declined_record(action, done, got))
        return Outcome(text.EXIT_TURN)
    if got.event == "ready":  # sent (F049's sender makes an unsent act `denied`); its status decides next
        return got
    if session.replan is not None:  # F179 (c): the re-check after the card refused
        io.err(f"{tag} {text.FOCUS_MOVED if session.replan == FOCUS_MOVED else text.RECHECK_FAILED}")
    return Outcome(text.EXIT_TURN)


def _declined_record(action: Any, done: Dispatched, got: Declined) -> str:
    decision = done.decision
    record = {"event": "declined", "action_id": str(action.id), "agent": str(action.agent.id),
              "decision_id": None if decision is None else decision.decision_id,
              "reason": got.reason.value}  # fmt: skip
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _reobserver(session: Session, target: Target, io: TurnIO, settings: RunSettings) -> Reobserve:
    """F179 (c): one fresh observation for the wait barrier, through the session's Sender (build_observe)."""

    async def reobserve() -> ObservationBody | None:
        got = await fetch_observation(session.sender(io.send), target, io.inbox, io.lost,
                                      labels=session.labels, clock=io.clock, timing=io.timing,
                                      grace_s=settings.reply_grace_s, agent=session.agent)  # fmt: skip
        return None if isinstance(got, Outcome) else got[0].body

    return reobserve


def _pid(pid: int | None) -> int | None:
    return pid if type(pid) is int and 1 <= pid <= 2147483647 else None


async def _collect(
    session: Session, settings: RunSettings, io: TurnIO, prompt: PlannerPrompt, app: AppRef, turn: TurnId,
    prompt_ms: float,
) -> list[NumberedLine] | str:  # fmt: skip
    """Every line of the turn, or the fixed discard line. Nothing is dispatched until the turn is whole."""
    request = ProviderRequest(agent=session.agent.id, turn=turn, app=app, model=settings.model or "",
                              system=prompt.system, prompt=prompt.user,
                              max_output_tokens=MAX_OUTPUT_TOKENS)  # fmt: skip
    counts = PromptCounts(chars=prompt.chars, est_tokens=prompt.est_tokens, trimmed_rows=prompt.trimmed_rows,
                          ms=prompt_ms)  # fmt: skip
    stream = TurnStream(turn, session.ledger)
    lines: list[NumberedLine] = []
    tally = run_cost.Tally()
    call = run_cost.Call(provider=str(getattr(settings.provider, "name", "")), model=request.model,
                         custom_host=settings.custom_host, app=app, turn=turn,
                         est_tokens=prompt.est_tokens)  # fmt: skip
    timing = io.timing or _NoSpans()
    try:
        chunks = stream_turn(settings.provider, request, timing=timing, clock=io.clock,
                             first_chunk_timeout_s=FIRST_CHUNK_TIMEOUT_S, idle_timeout_s=IDLE_TIMEOUT_S,
                             prompt_counts=counts)  # fmt: skip
        async with contextlib.aclosing(chunks):
            async for chunk in chunks:
                tally.see(chunk)
                if chunk.truncated:
                    session.ledger.close(turn)
                    return text.DISCARD_TRUNCATED
                lines += stream.feed(chunk.seq, chunk.text)
        lines += stream.finish()
    except VisionRefused:
        tally.not_sent = True  # refused before anything was sent (F089): nothing to price
        session.ledger.close(turn)
        raise
    except ProviderError:
        tally.provider_error = True
        session.ledger.close(turn)
        return text.DISCARD_PROVIDER
    except TurnAborted:  # LineConflict included; the stream already closed the turn in the ledger
        return text.DISCARD_STREAM
    finally:  # the one recording point: ok, discarded, cancelled or stopped (F116 rev 2 item 9)
        run_cost.record(session, call, tally, timing, io.clock)
    return lines
