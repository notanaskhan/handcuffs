"""`hc run "<task>" --app <name|bundle id> [--private] [--live]` (F030): one planner turn, Rehearsal by
default.
`--private` (F042) is Private mode: only the target app may be observed or acted on; the session, the gate and
the client (HC_PRIVATE_APP) all hold it, and the header says so.

Start order, so every refusal comes before anything is spawned or claimed: arguments, the task's size, the
target app, the host app (kernel facts, hc.cli.host; exit 8 if unknown or if it is the target), the planner
route (routing.toml, exit 9), then the session with its one Gate (rules, exit 10). Then, only with `--live`
(F036, ADR 0030), the typed phrase (hc.cli.live_phrase): a wrong phrase, no terminal or EOF prints a fixed
line and the run rehearses; Ctrl-C exits 130. Only then the link starts the listener and the client;
`hc.session.run_once` owns the turn and releases its claim on every exit. The session's end closes the run's
connection pool (F090) on every exit.
With the phrase accepted, the run arms once the client said hello (`hc.session.live_arm.arm_live`) and the
header (Live or Rehearsal) is printed after that answer; without `--live` the header is printed before the
link starts, as always. The task is never echoed.
Stop (F034): one StopSwitch per run, shared by the link (signals, lost client), the Router (a wire `stop`,
answered with `stopped`) and the session; the turn runs as a task the switch tracks and can cancel. F036: the
run's LiveRun stop hook is installed first thing in the body; every end of the body disarms (`quit` or
`error`) and the link drains the disarm before it closes the session.
F183: once armed (and only then), one ConfirmQueue with the terminal prompter, registered with the switch,
gives a Live confirm decision its must-approve card (hc.session.live_confirm). Every line the run prints goes
through one OutputHold, held while a card is up and released before the final outcome is written.
F063: once the task's turn has ended, still armed and not stopped, the run offers undo on the same terminal
prompter (hc.session.undo_offer), as a task the switch tracks; Live is re-checked before each undo.
F191: the task's TaskApps (hc.session.task_apps) on the session's Sender, bound to the router for the turn.
Live harness: `--live --harness-confirm` replaces the typed phrase only inside an attested harness VM
(hc.cli.harness_vm, checked at the phrase's place); anywhere else the run exits 18 before anything is spawned.
"""

import asyncio
import os
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hc.agents import CLI_PROFILE
from hc.cli import harness_vm
from hc.cli.host import host_bundle_ids
from hc.cli.link import Link, LinkConfig, emit
from hc.cli.live_phrase import PhraseReader, tty_reader
from hc.cli.out_hold import OutputHold
from hc.cli.spawn import DEFAULT_RUN_DIR, client_path
from hc.cli.task_body import route_for, run_one, settings_for
from hc.core.refs import AppRef
from hc.session import live_text, observe_once, observe_text, planner_route, task_apps
from hc.session import run_text as text
from hc.session.act_send import ActSender, UndoJournal
from hc.session.arming import ArmExchange
from hc.session.confirm import ConfirmQueue
from hc.session.confirm_terminal import TerminalPrompter
from hc.session.confirm_types import AsyncClock, LoopClock, Prompter
from hc.session.live import LiveState
from hc.session.live_arm import LiveRun, arm_live
from hc.session.live_confirm import LiveConfirm
from hc.session.observe_once import Outcome, Target
from hc.session.router import Router
from hc.session.run_once import RunSettings, TurnIO, check_task
from hc.session.session import RUN_AGENT, Session, build_session
from hc.session.stop import StopSwitch, run_tracked
from hc.session.tap_watch import TapWatch
from hc.session.undo_offer import offer as offer_undo

HostReader = Callable[[], frozenset[str] | None]


@dataclass(kw_only=True)
class RunConfig(LinkConfig):
    host: HostReader = host_bundle_ids
    # The session config: tests set settings.provider (a FakeProvider); the CLI never does.
    settings: RunSettings = field(default_factory=RunSettings)
    cache_dir: Path | None = None  # F089: `hc check` results, for the slow-model warning at start
    # F036: the `--live` phrase prompt (None: the real terminal reader); the arm wait's sleep (tests fake it)
    read_phrase: PhraseReader | None = field(default=None, repr=False)
    arm_sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep, repr=False)
    # Live harness: what --harness-confirm's attestation reads (None: the real machine; tests fake it)
    harness_probe: harness_vm.Probe | None = field(default=None, repr=False)
    # F183 test seams (None in production: the real terminal prompter and the loop's clock)
    prompter: Prompter | None = field(default=None, repr=False)
    confirm_clock: AsyncClock | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class RunArgs:
    task: str
    app: str
    live: bool = False
    private: bool = False
    no_release_replay: bool = False  # F033 kill switch for the startup release replay (ADR 0011)
    ask_before_bring_forward: bool = False  # F053: stricter only; the agent's toggle can only be turned on
    harness_confirm: bool = False  # live harness: honoured only in an attested harness VM (hc.cli.harness_vm)


def parse_args(args: list[str]) -> RunArgs | None:
    task: str | None = None
    app: str | None = None
    live = False
    private = False
    no_replay = False
    ask_first = False
    harness = False
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        if arg == "--live":
            live = True
        elif arg == "--private" and not private:
            private = True
        elif arg == "--no-release-replay" and not no_replay:
            no_replay = True
        elif arg == "--ask-before-bring-forward" and not ask_first:
            ask_first = True
        elif arg == "--harness-confirm" and not harness:
            harness = True
        elif arg == "--app" and rest and app is None:
            app = rest.pop(0)
        elif arg.startswith("--app=") and app is None:
            app = arg.removeprefix("--app=")
        elif arg.startswith("-") or task is not None:
            return None
        else:
            task = arg
    if task is None or not app or (harness and not live):
        return None
    return RunArgs(task, app, live, private, no_replay, ask_first, harness)


def ask_first(args: RunArgs) -> bool:
    """F053: the run agent's toggle (CLI_PROFILE, Q11: off) OR the stricter-only flag."""
    return CLI_PROFILE.ask_before_bring_forward or args.ask_before_bring_forward is True


def _ask_phrase(cfg: RunConfig, out: OutputHold, agent: str, app: str,
                harness: bool = False) -> Outcome | bool:  # fmt: skip
    """F036: True when the phrase was typed; False (after its fixed line) to rehearse; Ctrl-C: the outcome.
    Live harness: with --harness-confirm, the attestation instead of the phrase; refused: exit 18."""
    if harness:
        if not harness_vm.attested(cfg.harness_probe):
            return Outcome(text.EXIT_HARNESS, stderr=harness_vm.REFUSED)
        out.line(cfg.stderr, harness_vm.ACCEPTED)
        return True
    reader = cfg.read_phrase or tty_reader(sys.stdin, cfg.stderr)
    answer = reader(live_text.prompt(agent, app))
    if answer == "interrupted":
        return Outcome(text.EXIT_INTERRUPTED, stderr=observe_text.INTERRUPTED)
    if answer == "accepted":
        return True
    out.line(cfg.stderr, live_text.LIVE_NEEDS_TTY if answer == "no_tty" else live_text.LIVE_WRONG_PHRASE)
    return False


async def run_task(args: RunArgs, cfg: RunConfig) -> int:
    refused = check_task(args.task)
    if refused is not None:
        return emit(cfg, refused)
    target = observe_once.resolve_target(args.app)
    if isinstance(target, Outcome):
        return emit(cfg, target)
    found: Target = target
    hosts = cfg.host()
    if hosts is None:
        return emit(cfg, Outcome(text.EXIT_SELF, stderr=text.HOST_UNKNOWN))
    route = route_for(cfg.settings, cfg.clock, cfg.cache_dir, args.private)
    if isinstance(route, Outcome):
        return emit(cfg, route)
    switch = StopSwitch()
    out = OutputHold(lambda stream, line: _line(stream, line))  # F183: held while a confirm card is up
    live = LiveState()  # F036: unarmed (Rehearsal) unless arm_live arms it
    tap = TapWatch(switch, live=live)  # F035: the client's stop tap, mirrored; ends Live when it isn't ok
    exchange = ArmExchange(clock=cfg.clock, sleep=cfg.arm_sleep, stopped=switch.is_stopped)
    router = Router(observe_once.Inbox(stopped=switch.is_stopped), switch, clock=cfg.clock, tap=tap,
                    arming=exchange)  # fmt: skip
    inbox = router.inbox
    cfg.private_app = found.bundle_id if args.private else None
    cfg.release_replay = not args.no_release_replay
    link = Link(cfg, found.bundle_id, router.handle, switch, tap=tap, arming=exchange)
    app = AppRef(bundle_id=found.bundle_id, pid=None, name=found.name)
    # F049: the one act sender; its outbox is the server's (only dispatcher acts are written, once).
    # F062: its undo journal, latched to the one app in Private mode (in memory only; cleared at session end).
    acts = ActSender(stopped=switch.is_stopped, clock=cfg.clock, outbox=link.outbox, arm_id=live.arm_id,
                     emit=lambda s: out.line(cfg.stdout, s), timing=link.timing,
                     journal=UndoJournal(private_app=cfg.private_app))  # fmt: skip
    router.acts, router.brings = acts.results, acts.bring_results  # F053: bring answers, apart from acts
    session = build_session(target=app, self_bundle_ids=hosts, emit=lambda s: out.line(cfg.stdout, s),
                            tickets=link.issuer, clock=cfg.clock,
                            pool=route.pool, private=args.private, stop=switch, decisions=route.decisions,
                            timing=link.timing, live=live, acts=acts,
                            ask_before_bring_forward=ask_first(args))  # fmt: skip
    if isinstance(session, Outcome):
        link.close_unstarted()
        await route.aclose()
        return emit(cfg, session)
    ready: Session = session
    wants_live = False
    if args.live:  # F036: after every start refusal, before anything is spawned
        asked = _ask_phrase(cfg, out, RUN_AGENT.name, found.name, args.harness_confirm)
        if isinstance(asked, Outcome):
            link.close_unstarted()
            await ready.aclose()
            return emit(cfg, asked)
        wants_live = asked
    rehearsal_header = text.header(RUN_AGENT.name, found.name, private=args.private)
    labels = f"{text.labels_line(ready.labels)} · {text.who(RUN_AGENT.name, found.name)}"  # F188 D6
    if not wants_live:  # the header only once nothing can refuse at start
        out.line(cfg.stdout, rehearsal_header)
        out.line(cfg.stdout, labels)
    if route.disclosure:
        out.line(cfg.stdout, route.disclosure)
    for warning in route.warnings:
        out.line(cfg.stderr, warning)
    settings = settings_for(route, cfg.settings)

    async def body(send: Any, lost: asyncio.Event, transport_ms: float) -> Outcome:
        router.bind(send, link.timing)  # replies to `stop` go out through the session's send
        acts.bind(send)
        acts.show_overlay("overlay" in link.authed.result().capabilities)  # F053: the notice, if rendered
        run = LiveRun(exchange, live, switch, send)
        run.install()  # first: a stop from here on ends a pending arm wait and disarms
        confirm: LiveConfirm | None = None
        prompter = cfg.prompter or TerminalPrompter()  # F183 card and F063 undo offer: one terminal
        try:
            if wants_live:
                verdict = await arm_live(run, link.authed.result(), tap, clock=cfg.clock, timing=link.timing,
                                         app=found.bundle_id)  # fmt: skip
                if verdict.text is not None:
                    out.line(cfg.stderr, verdict.text)
                armed_header = live_text.header(RUN_AGENT.name, found.name, private=args.private)
                # Live only if still armed: the tap check right after arming may already have stopped the run.
                armed = verdict.armed and live.armed
                out.line(cfg.stdout, armed_header if armed else rehearsal_header)
                out.line(cfg.stdout, labels)
                if armed:  # F183: the card exists only once the run is armed Live
                    confirm = _live_confirm(cfg, ready, switch, live, out, link.timing, prompter)
            ready.apps = task_apps.for_session(ready, send, link.authed.result(), clock=cfg.clock,
                                               timing=link.timing)  # fmt: skip
            with task_apps.bound(router, ready.apps):
                outcome = await run_one(ready, args.task, settings, switch=switch, send=send, inbox=inbox,
                                        lost=lost, clock=cfg.clock, timing=link.timing,
                                        out=lambda s: out.line(cfg.stdout, s),
                                        err=lambda s: out.line(cfg.stderr, s), card=confirm)  # fmt: skip
            if live.armed and not switch.stopped:  # F063 (Rev 2 V6): Live itself, not `confirm`
                io = TurnIO(send=send, inbox=inbox, lost=lost, clock=cfg.clock, timing=link.timing,
                            out=lambda s: out.line(cfg.stdout, s),
                            err=lambda s: out.line(cfg.stderr, s))  # fmt: skip
                outcome = await run_tracked(switch, RUN_AGENT.id, _undo_offer(ready, io, prompter, live, cfg,
                                                                              outcome))  # fmt: skip
        except BaseException:
            run.finish("error")
            raise
        run.finish("quit")
        return outcome

    try:
        try:
            outcome = await link.main(body)
        finally:
            out.release()  # nothing held is ever lost, whatever ended the run
        return emit(cfg, outcome)
    finally:
        await ready.aclose()


async def _undo_offer(session: Session, io: TurnIO, prompter: Prompter, live: LiveState, cfg: RunConfig,
                      outcome: Outcome) -> Outcome:  # fmt: skip
    """F063: the offer, then the task's own outcome (the offer never changes it; a stop does)."""
    await offer_undo(session, io, prompter, armed=lambda: live.armed, clock=cfg.confirm_clock or LoopClock())
    return outcome


def _live_confirm(cfg: RunConfig, session: Session, switch: StopSwitch, live: LiveState, out: OutputHold,
                  timing: Any, prompter: Prompter) -> LiveConfirm:  # fmt: skip
    """F183: the run's one queue on the terminal, registered with the stop switch (F034)."""
    clock = cfg.confirm_clock or LoopClock()
    queue = ConfirmQueue(prompter, clock=clock)
    switch.register_queue(queue, lambda s: out.line(cfg.stdout, s))
    return LiveConfirm(queue, session, armed=lambda: live.armed, out=out, clock=clock, timing=timing)


def _line(stream: Any, line: str) -> None:
    stream.write(line + "\n")
    stream.flush()


def run_main(args: list[str]) -> int:
    parsed = parse_args(args)
    if parsed is None:
        print(text.USAGE, file=sys.stderr)
        return text.EXIT_USAGE
    cfg = RunConfig(run_dir=DEFAULT_RUN_DIR, timing_dir=observe_once.default_timing_dir(),
                    client=client_path(os.environ), cache_dir=planner_route.DEFAULT_CACHE_DIR)  # fmt: skip
    return asyncio.run(run_task(parsed, cfg))
