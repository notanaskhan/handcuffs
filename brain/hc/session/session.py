"""One `Session` per run (F030): the single Gate, the claims, the fence tag, the one path to the dispatcher.

Built at start, before the client is spawned, so a corrupt rules file fails there (`build_session` maps it
to exit 10, F018 eval). It holds:
- one `Gate(default_stages())`: the risk stage keeps per-turn memory on its instance, so every action of
  every path uses this one (F045). No other `Gate(` is built under hc/session (guardrail);
- one `ClaimRegistry`; the target app is claimed before the first decide and released at the end (F041);
- `fence.new_tag()`, called exactly once per session (F015), never a test tag;
- the agent `agt_cli` with `CLI_RUN_PROFILE` (Reads and Types on, Sends and Spends off: documented here,
  never a silent default; F040, Rev 2 item 4). Live (F036) must not inherit a looser profile;
- a pre-built `GateContext`: Rehearsal, `allowed_apps` = the target, `self_bundle_ids` = the client plus
  the host terminal/editor (F018, F043), the claims, the labels, the shown-view resolver and the fence tag
  (typed text holding it is denied, `deny.fence_text`, F047 Rev 4).
  `ui_language` (F179 (b)) is the target app's own, from each turn's observation (`begin_turn`); None (the
  start, unknown, any browser) is non-English to the gate. Never the Mac's; the constructor argument is a
  test seam no production caller passes (guardrail). `checks` is the session's DecisionChecks (F092): the
  routed decisions model or heuristics, awaited by the gate's `risk_model` stage on every path.

Private mode (F042): `private_app` is set once and never cleared; the GateContext carries it, `sender()`
puts it in every observe, and both action paths refuse, before the gate, another bundle or a pid this
turn's observation didn't verify. No warm-up while private (a warm HEAD leaks IP and timing early). F090:
`on_input_started()` warms the model connections, never waits or fails; `aclose()` closes the pool.

`submit()` / `submit_confirmed()` are the only callers of `dispatch` / `dispatch_confirmed` under hc/
(guardrail). Both refuse unshown or unknown refs before the gate (`deny.unknown_ref`, F098), run one action
at a time per agent (an asyncio.Lock, so the risk stage sees execution order) and wait while a confirm_must
prompt holds input (`hold()` / `release_hold()`, F043).
Stop (F034): `halt()` latches the session (no reset), releases its claim, clears the resolver and the wait
barrier, wakes hold waiters and revokes every decision for tickets; both paths check it after the hold wait
(`deny.stopped`), the dispatcher again after `decide`. Other agents get `CLI_RUN_PROFILE` rebound to them.
After a wait (F179 (c), refocus.py: `ask`, `wait`, any confirm via `mark_waited`, `submit_confirmed`) the
next app-touching action in armed Live re-observes first (`deny.focus_moved`/`recheck_failed`, `replan`).
"""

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
from hc.safety.focus_moved import FOCUS_MOVED
from hc.safety.gate import Gate, GateContext, Mode
from hc.safety.hard_deny import APP_TOUCHING, EXEMPT, RulesError
from hc.safety.private_mode import PRIVATE
from hc.safety.stages import default_stages
from hc.safety.stopped import STOPPED
from hc.safety.tickets import ConfirmedDecision, TicketIssuer
from hc.session import decision_cost
from hc.session import run_text as text
from hc.session.decisions_wiring import DecisionRoute, build_checks
from hc.session.observe_once import OBSERVE_AGENT, Outcome
from hc.session.profile_labels import labels_for
from hc.session.refocus import Judged, WaitBarrier
from hc.session.refusal import refuse
from hc.session.resolver import ShownResolver
from hc.session.sender import Send, Sender
from hc.session.stop import StopSwitch
from hc.telemetry.cost import CostMeter

log = logging.getLogger("hc.session")
RUN_AGENT = OBSERVE_AGENT  # agt_cli, the CLI's one agent
# The `hc run` profile (Rev 2 item 4): Reads and Types on; Sends and Spends off, so Rehearsal shows label
# denies for anything that would send or pay. Live (F036) must not inherit a looser profile.
# From the built-in profile `agt_cli` (F108): equal in value to Labels(reads, types on; sends, spends off).
CLI_RUN_PROFILE = labels_for(CLI_PROFILE, RUN_AGENT)
# The client helper is a bare executable and its hello carries no bundle id, so this fixed id (under the
# hard-deny `dev.handcuffs` self prefix) stands for it.
CLIENT_BUNDLE_ID = "dev.handcuffs.client"
UNKNOWN_REF = "deny.unknown_ref"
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
    ) -> None:
        """`live` (F036): the run's LiveState reader. It picks the gate's mode at each turn start and is the
        dispatcher's `armed`, re-read per action; the default is never Live (Rehearsal)."""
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
        self.labels = CLI_RUN_PROFILE if agent == RUN_AGENT else replace(CLI_RUN_PROFILE, agent=agent)
        self.target = target
        self.gate = Gate(default_stages(), clock=clock)  # the one Gate of this session
        self.claims = ClaimRegistry()
        self.tag = new_tag()  # once per session (F015)
        self.ledger = DispatchLedger()
        self.cost = CostMeter.load(
            clock
        )  # F116: running estimate per agent; a broken table never fails a run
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
                               private_app=self._private_app, checks=self.checks)  # fmt: skip
        self._emit = emit
        self._live = live
        self._halted = False
        self.barrier = WaitBarrier()  # F179 (c); the run wires `barrier.reobserve` (run_once)
        self.replan: str | None = None  # F179 (c): the refusal rule that ended the turn
        self._dispatcher = Dispatcher(self.gate, emit=emit, tickets=tickets, armed=live, clock=clock,
                                      stopped=self.is_stopped)  # fmt: skip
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
        language = None if is_browser(self.target.bundle_id) else app_language(language)
        self.ctx = replace(self.ctx, ui_language=language)  # F179: the only per-turn ui_language
        self.resolver.load(table, shown_refs)
        self._turn_pid = pid
        self.barrier.reset()
        self.replan = None

    def end_turn(self) -> None:
        self.resolver.clear()
        self._turn_pid = None
        self.barrier.reset()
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
        """The session's end: in-flight warms are cancelled and awaited, then the clients closed."""
        try:
            if self.pool is not None:
                await self.pool.aclose()
        finally:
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
            refused = self._refused_first(action) or await self._after_wait(action, judged)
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
            return done

    async def submit_confirmed(self, grant: ConfirmedDecision, action: Action) -> Dispatched:
        """The confirmed path (F037): same ref checks, lock and hold as `submit`. A ConfirmedDecision exists
        only after the user answered a card, so this always counts as after a wait (F179 (c))."""
        async with self._lock(action):
            self.barrier.mark()
            await self._unheld.wait()
            judged = self.barrier.take(action) if isinstance(action, Action) else None
            refused = self._refused_first(action) or await self._after_wait(action, judged)
            if refused is not None:
                return refused
            try:
                return await self._dispatcher.dispatch_confirmed(grant, action, self.ctx)
            finally:
                self.resolver.after(action)

    def _refused_first(self, action: Action) -> Dispatched | None:
        """Both paths, after the hold wait: a stop, an unshown or unknown ref, Private mode; else None."""
        if self.stopped:
            return self._refuse_stopped(action)
        if not self._known(action):
            return self._refuse(action, UNKNOWN_REF, "not in the shown table")
        if self._private_refusal(action):
            return self._refuse(action, PRIVATE, "private mode: one app only")
        return None

    async def _after_wait(self, action: Action, judged: Judged | None) -> Dispatched | None:
        """F179 (c): in armed Live, after a wait, an app-touching action re-observes before anything else."""
        if not (self.barrier.waited and isinstance(action, Action) and action.verb in APP_TOUCHING
                and self.ctx.mode is Mode.LIVE and self._dispatcher.armed_now()):  # fmt: skip
            return None
        rule = await self.barrier.recheck(judged, action, bundle=self.target.bundle_id, pid=self._turn_pid,
                                          clock=self._clock, timing=self._timing)  # fmt: skip
        if self.stopped:
            return self._refuse_stopped(action)
        if rule is None:
            return None
        self.replan = rule
        return self._refuse(action, rule, text.FOCUS_MOVED_WHY if rule == FOCUS_MOVED else text.RECHECK_WHY)

    def _refuse_stopped(self, action: Action) -> Dispatched:
        if not isinstance(action, Action):
            return Dispatched(None, "denied")
        return self._refuse(action, STOPPED, "stopped")

    def _lock(self, action: Action) -> asyncio.Lock:
        key = action.agent.id if isinstance(action, Action) else AgentId("agt_unknown")
        return self._locks.setdefault(key, asyncio.Lock())

    def _known(self, action: Action) -> bool:
        if not isinstance(action, Action) or action.target is None:
            return True  # not a ref problem; the dispatcher refuses bad input itself
        return self.resolver.knows(action.target)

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
) -> Session | Outcome:
    """The session, or a fixed outcome: exit 8 when the target is the host or the client (checked before
    any claim), exit 10 when the rules or the shipped browser list (core/data/browsers.json) don't load."""
    if is_self(target.bundle_id, frozenset({CLIENT_BUNDLE_ID, *self_bundle_ids})):
        return Outcome(text.EXIT_SELF, stderr=text.SELF_TARGET)
    try:
        return Session(target=target, self_bundle_ids=self_bundle_ids, emit=emit, tickets=tickets,
                       clock=clock, ui_language=ui_language, pool=pool, private=private,
                       stop=stop, decisions=decisions, timing=timing, live=live)  # fmt: skip
    except RulesError, ValueError, OSError, UnicodeError:  # RulesError is a ValueError; json's errors too
        return Outcome(text.EXIT_RULES, stderr=text.RULES_BROKEN)
