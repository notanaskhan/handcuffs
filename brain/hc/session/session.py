"""One `Session` per run (F030): the single Gate, the claims, the fence tag, the one path to the dispatcher.

Built at start, before the client is spawned, so a corrupt rules file fails there (`build_session` maps it
to exit 10, F018 eval). It holds one `Gate(default_stages())` (no other `Gate(` under hc/session, F045), one
`ClaimRegistry` (target claimed before the first decide, F041), one `fence.new_tag()` (F015); `agt_cli` with
`CLI_RUN_PROFILE` (all four labels on since F188, Sends/Spends one tap; Live never looser); a `GateContext`:
Rehearsal, the target as the one allowed app, `self_bundle_ids` = client plus host (F018, F043), claims,
labels, the shown-view resolver, the fence tag (F047), `ui_language` (F179 (b): the target app's own, per
turn; None = non-English, never the Mac's) and `checks` (F092).
Private mode (F042): one app, no warm-up. F049: `acts` (act_send) sends a `ready` act inside the lock.
`submit()` / `submit_confirmed()` alone call `dispatch` / `dispatch_confirmed` (guardrail): unknown refs are
refused first (`deny.unknown_ref`, F098), one action at a time per agent (an asyncio.Lock), and they wait
while a confirm_must prompt holds input (`hold()` / `release_hold()`, F043).
Stop (F034): `halt()` latches (no reset), releases the claim, clears the resolver and barrier, wakes hold
waiters and revokes all tickets; both paths and the dispatcher re-check it.
Armed Live (F050/F051, step_check.py): every act step, and after a wait (F179 (c): `ask`, `wait`, any confirm)
every app-touching action, observes afresh before the gate; a refusal sets `replan` (and `unreachable`). F191:
`apps` is the task's catalog (hc.session.task_apps), set by the CLI; it never reaches the gate in F191."""

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import replace

from hc.act.dispatcher import Dispatched, Dispatcher
from hc.agents import CLI_PROFILE
from hc.core.action import Action, Verb
from hc.core.browsers import is_browser
from hc.core.claims import ClaimConflict, ClaimError, ClaimRegistry
from hc.core.clock import Clock, SystemClock
from hc.core.ids import AgentId
from hc.core.language import app_language
from hc.core.refs import AgentRef, AppRef
from hc.core.spans import SpanRecorder
from hc.decide.checks import DecisionChecks
from hc.lang.dedupe import DispatchLedger
from hc.observe.fence import new_tag
from hc.observe.table import ElementTable
from hc.providers.pool import WARM_JOBS, ClientPool
from hc.safety import spend
from hc.safety.gate import Gate, GateContext, Mode
from hc.safety.hard_deny import EXEMPT, RulesError
from hc.safety.stages import default_stages
from hc.safety.tickets import ConfirmedDecision, TicketIssuer
from hc.session import cursor_target, decision_cost, session_steps
from hc.session import run_text as text
from hc.session.act_send import ActSender
from hc.session.decisions_wiring import DecisionRoute, build_checks
from hc.session.observe_once import OBSERVE_AGENT, Outcome
from hc.session.outcome_log import OutcomeLog
from hc.session.profile_labels import labels_for, session_labels
from hc.session.refocus import Judged, WaitBarrier
from hc.session.refusal import refuse
from hc.session.resolver import ShownResolver
from hc.session.sender import Send, Sender
from hc.session.session_focus import FocusState
from hc.session.step_check import StepCheck
from hc.session.stop import StopSwitch
from hc.session.task_apps import TaskApps
from hc.telemetry.cost import CostMeter

log = logging.getLogger("hc.session")
RUN_AGENT = OBSERVE_AGENT  # agt_cli, the CLI's one agent
# `hc run`'s profile, from `agt_cli` (F108): all four on since F188; the order guard needs money to tap spend.
CLI_RUN_PROFILE = labels_for(CLI_PROFILE, RUN_AGENT)
spend.order_guard(CLI_RUN_PROFILE)
# The client helper is a bare executable and its hello carries no bundle id, so this fixed id (under the
# hard-deny `dev.handcuffs` self prefix) stands for it.
CLIENT_BUNDLE_ID = "dev.handcuffs.client"
UNKNOWN_REF = session_steps.UNKNOWN_REF
SELF_PREFIX = "dev.handcuffs"


def _never() -> bool:
    return False


def is_self(bundle_id: str, self_ids: frozenset[str]) -> bool:
    folded = bundle_id.casefold()
    if folded == SELF_PREFIX or folded.startswith(SELF_PREFIX + "."):
        return True
    return folded in {b.casefold() for b in self_ids}


class Session:
    def __init__(
        self,
        *,
        target: AppRef,
        self_bundle_ids: frozenset[str],
        emit: Callable[[str], None],
        tickets: TicketIssuer | None = None,
        clock: Clock | None = None,
        ui_language: str | None = None,
        pool: ClientPool | None = None,
        private: bool = False,
        agent: AgentRef = RUN_AGENT,
        stop: StopSwitch,
        decisions: DecisionRoute | None = None,
        timing: SpanRecorder | None = None,
        live: Callable[[], bool] = _never,
        acts: ActSender | None = None,
        ask_before_bring_forward: bool = False,
        task_seq: int = 1,  # F185 (ADR 0051): the task epoch in every ticket (`hc run`: 1)
    ) -> None:
        """`live` (F036): the run's LiveState reader (mode at turn start; the dispatcher's `armed`).
        `ask_before_bring_forward` (F053): the agent's toggle; `self.focus` keeps the run's bring-forwards."""
        if type(private) is not bool:
            raise TypeError("Session private must be a bool")
        if type(stop) is not StopSwitch:
            raise TypeError("Session needs the run's StopSwitch (stop=)")
        if type(agent) is not AgentRef:
            raise TypeError("Session agent must be an AgentRef")
        self.agent = agent
        self._private_app = target.bundle_id if private else None
        self._turn_pid: int | None = None
        self.pool = pool
        self.labels = session_labels(CLI_RUN_PROFILE, agent)  # F188 L3: the app's labels line reads the same
        self.target = target
        self.gate = Gate(default_stages(), clock=clock)  # the one Gate of this session
        self.claims = ClaimRegistry()
        self.tag = new_tag()  # once per session (F015)
        self.ledger = DispatchLedger()
        self.cost = CostMeter.load(clock)  # F116: running estimate per agent; a broken table never fails runs
        self.resolver = ShownResolver()
        self.self_bundle_ids = frozenset({CLIENT_BUNDLE_ID, *self_bundle_ids})
        self._clock: Clock = clock or SystemClock()
        self._timing: SpanRecorder = timing if timing is not None else decision_cost.NoSpans()
        self.decision_calls = decision_cost.DecisionCalls(custom_host=decisions is not None
                                                          and decisions.custom_host is True)  # fmt: skip
        self.checks: DecisionChecks = build_checks(decisions, tag=self.tag, clock=self._clock, timing=timing,
                                                   on_call=self.decision_calls.open)  # fmt: skip
        if is_browser(target.bundle_id):
            ui_language = None  # web pages carry their own language: treated as non-English
        self.ctx = GateContext(resolver=self.resolver, mode=Mode.REHEARSAL, ui_language=ui_language,
                               allowed_apps=(target,), self_bundle_ids=self.self_bundle_ids,
                               claims=self.claims, labels=self.labels, fence_tag=self.tag,
                               private_app=self._private_app, checks=self.checks,
                               ask_before_bring_forward=ask_before_bring_forward)  # fmt: skip
        self.focus = FocusState(ask_first=ask_before_bring_forward)  # F053 (session_focus.py)
        self._emit = emit
        self._live, self._acts = live, acts
        self._halted, self.replaced = False, False  # F185 `replaced` (TaskScope): no turn-end bring_back
        if acts is not None:  # F185 Rev 2 R5: an act built before this session halts is never written
            acts.watch(self.is_stopped)
        self.barrier = WaitBarrier()  # F179 (c)
        self.steps = StepCheck()  # F050/F051: the run wires `steps.observe` (run_once)
        self.replan: str | None = None  # F179 (c), F050/F051: the refusal rule that ended the turn
        self.unreachable: str | None = None  # F051: the reach code of a step refused as unreachable (F053)
        self.outcomes = OutcomeLog()  # F061: step outcomes and per-app failure counters (in memory only)
        self.step_before: tuple[str, bool | None] | None = None  # F061: (action id, selected) at step check
        self.apps: TaskApps | None = None  # F191: started in run_turn right after the claim, never awaited
        self._dispatcher = Dispatcher(self.gate, emit=emit, tickets=tickets, armed=live, clock=clock,
                                      stopped=self.is_stopped, outbox=acts.outbox if acts else None,
                                      arm_id=getattr(acts or live, "arm_id", lambda: None),
                                      task_seq=task_seq)  # fmt: skip
        self._locks: dict[AgentId, asyncio.Lock] = {}
        self._unheld = asyncio.Event()
        self._unheld.set()
        self.stop_switch = stop  # the run's one switch, shared by every agent (required: no private default)
        self.stop_switch.register(self)  # last: a switch already stopped halts this session at once

    # --- claims (F041) -------------------------------------------------------------------------------------

    def claim_target(self) -> Outcome | None:
        """Claim the target before the first decide; a conflict is a fixed message with no ids."""
        try:
            self.claims.claim(self.agent, self.target)
        except ClaimConflict:
            return Outcome(text.EXIT_CLAIM, stderr=text.CLAIM_CONFLICT)
        return None

    def release_target(self) -> None:
        with contextlib.suppress(ClaimError):  # held by someone else: not ours to release
            self.claims.release(self.agent, self.target.bundle_id)

    def holds_target(self) -> bool:
        holder = self.claims.holder(self.target.bundle_id)
        return holder is not None and holder.id == self.agent.id

    # --- turns ---------------------------------------------------------------------------------------------

    def begin_turn(
        self, table: ElementTable, shown_refs: frozenset[str], pid: int | None = None, *, language: object
    ) -> None:
        """Load the shown table; `pid` is the process this turn's observation verified (Private mode) and
        `language` its `app_language` (F179 (b); None, a browser or anything malformed: None). A fresh
        observation clears the wait barrier. A stopped session loads nothing: every ref stays unknown."""
        if self.stopped:
            return
        # F036: the one place Mode.LIVE is produced (tests/guardrails/live_path.py); labels never loosen.
        # Never lowered here: a run stops or ends when it disarms; the dispatcher re-reads `armed` per action.
        if self._live() is True:
            self.ctx = replace(self.ctx, mode=Mode.LIVE)
        self._turn_language(language)
        self.resolver.load(table, shown_refs)
        self._turn_pid = pid
        self.barrier.reset()
        self.replan = self.unreachable = None

    def _turn_language(self, language: object) -> None:
        code = None if is_browser(self.target.bundle_id) else app_language(language)
        self.ctx = replace(self.ctx, ui_language=code)  # F179 (b): live_path.language_store pins it

    def end_turn(self) -> None:
        self.resolver.clear()
        self.step_before = None
        self._turn_pid = None
        self.barrier.reset()
        if self._acts is not None:
            self._acts.outbox.clear()  # F049: nothing built this turn and not sent can go out later
        self.flush_costs()

    def mark_waited(self) -> None:
        """F179 (c): the user was asked something; the next app-touching Live action re-observes first."""
        self.barrier.mark()

    def flush_costs(self, *, final: bool = False) -> None:
        """F151: book the finished decisions-model calls into the running estimate (never on the gate path;
        never raises). `final` (at close) also books calls still running, as unknown."""
        with contextlib.suppress(Exception):
            decision_cost.flush(self.decision_calls, self.cost, timing=self._timing, clock=self._clock,
                                final=final)  # fmt: skip

    # --- Private mode (F042) -------------------------------------------------------------------------------

    @property
    def private_app(self) -> str | None:
        return self._private_app

    def sender(self, send: Send) -> Sender:
        """The run's one sender: every observe it builds carries this session's private app."""
        return Sender(send, private_app=self._private_app)

    def _private_refusal(self, action: Action) -> bool:
        """True when Private mode refuses the action: another app (exact compare), or an unverified pid."""
        if self._private_app is None or not isinstance(action, Action) or action.verb in EXEMPT:
            return False
        app = action.app
        return app.bundle_id != self._private_app or app.pid is None or app.pid != self._turn_pid

    # --- warm connections (F090) ---------------------------------------------------------------------------

    def on_input_started(self, timing: SpanRecorder | None = None) -> None:
        """Start warming each routed model job's connection; returns at once. Needs a running loop."""
        if self.pool is None or self._private_app is not None:
            return  # Private mode: no warm HEAD to the provider (F090 security review)
        for job in sorted(WARM_JOBS, reverse=True):  # planner first, then decisions
            self.pool.warm(job, agent=self.agent.id, app=self.target.bundle_id, timing=timing)

    async def aclose(self) -> None:
        """The session's end: in-flight warms are cancelled and awaited, then the clients closed. The undo
        journal (F062) is dropped here, never earlier: a stop keeps it, so "undo that" works after a stop."""
        try:
            if self.pool is not None:
                await self.pool.aclose()
        finally:
            if self._acts is not None:
                self._acts.journal.clear()
            self.flush_costs(final=True)

    # --- confirm_must hold (F043) --------------------------------------------------------------------------

    def hold(self) -> None:
        """While held, no input is dispatched for any agent (a confirm_must prompt is pending). A stopped
        session never holds: its waiters must wake and be refused."""
        if not self.stopped:
            self._unheld.clear()

    def release_hold(self) -> None:
        self._unheld.set()

    @property
    def held(self) -> bool:
        return not self._unheld.is_set()

    # --- stop (F034) ---------------------------------------------------------------------------------------

    @property
    def stopped(self) -> bool:
        return self._halted or self.stop_switch.stopped

    def is_stopped(self) -> bool:
        """The dispatcher's stop check: this session's latch or the run's switch."""
        return self.stopped

    def halt(self) -> None:
        """The StopSwitch's call (synchronous, never awaits): latch and wake first, then revoke the tickets,
        then release and clear. Each step after the latch runs on its own: one failing never skips the next
        (F034 security review)."""
        self._halted = True
        self._unheld.set()  # hold waiters wake, see the stop and are refused
        steps = (
            self._dispatcher.revoke_tickets,
            self.release_target,
            self.resolver.clear,
            self.barrier.reset,
            *((self._acts.halt,) if self._acts is not None else ()),  # F049: unsent acts dropped, waits end
        )
        for step in steps:
            try:
                step()
            except Exception as err:
                log.warning("halt: a step raised %s", type(err).__name__)
        self._turn_pid = None

    # --- the one path to the dispatcher --------------------------------------------------------------------

    async def submit(self, action: Action) -> Dispatched:
        async with self._lock(action):
            await self._unheld.wait()
            judged = self.barrier.snapshot(action, self.resolver) if isinstance(action, Action) else None
            refused = self._refused_first(action) or await self._before_step(action, judged)
            if refused is not None:
                return refused
            try:
                done = await self._dispatcher.dispatch(action, self.ctx)
            finally:
                self.resolver.after(action)
                if isinstance(action, Action) and action.verb in (Verb.ASK, Verb.WAIT):
                    self.barrier.mark()  # an answer or a pause: the app ran on (F179 (c))
            if done.event == "held" and judged is not None:
                self.barrier.remember(action, judged)  # what a later confirm is checked against
            return await self._deliver(done, action)

    async def submit_confirmed(self, grant: ConfirmedDecision, action: Action) -> Dispatched:
        """The confirmed path (F037): same ref checks, lock and hold as `submit`. A ConfirmedDecision exists
        only after the user answered a card, so this always counts as after a wait (F179 (c))."""
        async with self._lock(action):
            self.barrier.mark()
            await self._unheld.wait()
            judged = self.barrier.take(action) if isinstance(action, Action) else None
            refused = self._refused_first(action) or await self._before_step(action, judged)
            if refused is not None:
                return refused
            try:
                done = await self._dispatcher.dispatch_confirmed(grant, action, self.ctx)
                return await self._deliver(done, action)
            finally:
                self.resolver.after(action)

    def _refused_first(self, action: Action) -> Dispatched | None:
        return session_steps.refused_first(self, action)

    async def _before_step(self, action: Action, judged: Judged | None) -> Dispatched | None:
        return await session_steps.before_step(self, action, judged, armed=self._dispatcher.armed_now,
                                               clock=self._clock)  # fmt: skip

    @property
    def turn_pid(self) -> int | None:
        return self._turn_pid  # F053: the process this turn's observation verified

    @property
    def acts(self) -> ActSender | None:
        return self._acts  # F053: the turn end's bring_back goes through the run's sender

    async def _deliver(self, done: Dispatched, action: Action) -> Dispatched:
        done = cursor_target.attach(done, self.resolver)  # F069: every path's act carries its cursor point
        return done if self._acts is None else await self._acts.deliver(done, action)  # F049; F061

    def _refuse_stopped(self, action: Action) -> Dispatched:
        return session_steps.refuse_stopped(self, action)

    def _lock(self, action: Action) -> asyncio.Lock:
        key = action.agent.id if isinstance(action, Action) else AgentId("agt_unknown")
        return self._locks.setdefault(key, asyncio.Lock())

    def _refuse(self, action: Action, rule_id: str, why: str) -> Dispatched:
        """A fixed denied line and record, before the gate (hc.session.refusal)."""
        return refuse(self._emit, action, rule_id, why)


def build_session(
    *,
    target: AppRef,
    self_bundle_ids: frozenset[str],
    emit: Callable[[str], None],
    tickets: TicketIssuer | None,
    clock: Clock | None = None,
    ui_language: str | None = None,
    pool: ClientPool | None = None,
    private: bool = False,
    stop: StopSwitch,
    decisions: DecisionRoute | None = None,
    timing: SpanRecorder | None = None,
    live: Callable[[], bool] = _never,
    acts: ActSender | None = None,
    ask_before_bring_forward: bool = False,
    task_seq: int = 1,
) -> Session | Outcome:
    """The session, or a fixed outcome: exit 8 when the target is the host or the client (checked before
    any claim), exit 10 when the rules or the shipped browser list (core/data/browsers.json) don't load."""
    if is_self(target.bundle_id, frozenset({CLIENT_BUNDLE_ID, *self_bundle_ids})):
        return Outcome(text.EXIT_SELF, stderr=text.SELF_TARGET)
    try:
        return Session(target=target, self_bundle_ids=self_bundle_ids, emit=emit, tickets=tickets,
                       clock=clock, ui_language=ui_language, pool=pool, private=private,
                       stop=stop, decisions=decisions, timing=timing, live=live, acts=acts,
                       ask_before_bring_forward=ask_before_bring_forward, task_seq=task_seq)  # fmt: skip
    except RulesError, ValueError, OSError, UnicodeError:  # RulesError is a ValueError; json's errors too
        return Outcome(text.EXIT_RULES, stderr=text.RULES_BROKEN)
