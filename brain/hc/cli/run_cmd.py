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
"""

import asyncio
import os
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from hc.cli.host import host_bundle_ids
from hc.cli.link import Link, LinkConfig, emit
from hc.cli.live_phrase import PhraseReader, tty_reader
from hc.cli.spawn import DEFAULT_RUN_DIR, client_path
from hc.core.refs import AppRef
from hc.session import live_text, observe_once, observe_text, planner_route
from hc.session import run_text as text
from hc.session.act_send import ActSender
from hc.session.arming import ArmExchange
from hc.session.decisions_wiring import DecisionRoute
from hc.session.live import LiveState
from hc.session.live_arm import LiveRun, arm_live
from hc.session.observe_once import Outcome, Target
from hc.session.planner_route import PlannerRoute, load_planner
from hc.session.router import Router
from hc.session.run_once import RunSettings, TurnIO, check_task, run_turn
from hc.session.session import RUN_AGENT, Session, build_session
from hc.session.stop import StopSwitch, run_tracked
from hc.session.tap_watch import TapWatch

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


@dataclass(frozen=True, slots=True)
class RunArgs:
    task: str
    app: str
    live: bool = False
    private: bool = False
    no_release_replay: bool = False  # F033 kill switch for the startup release replay (ADR 0011)


def parse_args(args: list[str]) -> RunArgs | None:
    task: str | None = None
    app: str | None = None
    live = False
    private = False
    no_replay = False
    rest = list(args)
    while rest:
        arg = rest.pop(0)
        if arg == "--live":
            live = True
        elif arg == "--private" and not private:
            private = True
        elif arg == "--no-release-replay" and not no_replay:
            no_replay = True
        elif arg == "--app" and rest and app is None:
            app = rest.pop(0)
        elif arg.startswith("--app=") and app is None:
            app = arg.removeprefix("--app=")
        elif arg.startswith("-") or task is not None:
            return None
        else:
            task = arg
    if task is None or not app:
        return None
    return RunArgs(task, app, live, private, no_replay)


def _route(cfg: RunConfig, private: bool) -> PlannerRoute | Outcome:
    if cfg.settings.provider is not None:  # tests only: injected through the session config
        decisions = cfg.settings.decisions_provider
        route = (
            None if decisions is None else DecisionRoute(decisions, cfg.settings.decisions_model or "fake")
        )
        return PlannerRoute(provider=cfg.settings.provider, model=cfg.settings.model or "fake-model",
                            custom_host=cfg.settings.custom_host, decisions=route)  # fmt: skip
    return load_planner(cfg.clock, cache_dir=cfg.cache_dir, private=private)


def _ask_phrase(cfg: RunConfig, agent: str, app: str) -> Outcome | bool:
    """F036: True when the phrase was typed; False (after its fixed line) to rehearse; Ctrl-C: the outcome."""
    reader = cfg.read_phrase or tty_reader(sys.stdin, cfg.stderr)
    answer = reader(live_text.prompt(agent, app))
    if answer == "interrupted":
        return Outcome(text.EXIT_INTERRUPTED, stderr=observe_text.INTERRUPTED)
    if answer == "accepted":
        return True
    _line(cfg.stderr, live_text.LIVE_NEEDS_TTY if answer == "no_tty" else live_text.LIVE_WRONG_PHRASE)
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
    route = _route(cfg, args.private)
    if isinstance(route, Outcome):
        return emit(cfg, route)
    switch = StopSwitch()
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
    acts = ActSender(stopped=switch.is_stopped, clock=cfg.clock, outbox=link.outbox, arm_id=live.arm_id,
                     emit=lambda s: _line(cfg.stdout, s), timing=link.timing)  # fmt: skip
    router.acts = acts.results
    session = build_session(target=app, self_bundle_ids=hosts, emit=lambda s: _line(cfg.stdout, s),
                            tickets=link.issuer, clock=cfg.clock,
                            pool=route.pool, private=args.private, stop=switch, decisions=route.decisions,
                            timing=link.timing, live=live, acts=acts)  # fmt: skip
    if isinstance(session, Outcome):
        link.close_unstarted()
        await route.aclose()
        return emit(cfg, session)
    ready: Session = session
    wants_live = False
    if args.live:  # F036: after every start refusal, before anything is spawned
        asked = _ask_phrase(cfg, RUN_AGENT.name, found.name)
        if isinstance(asked, Outcome):
            link.close_unstarted()
            await ready.aclose()
            return emit(cfg, asked)
        wants_live = asked
    rehearsal_header = text.header(RUN_AGENT.name, found.name, private=args.private)
    if not wants_live:  # the header only once nothing can refuse at start
        _line(cfg.stdout, rehearsal_header)
    if route.disclosure:
        _line(cfg.stdout, route.disclosure)
    for warning in route.warnings:
        _line(cfg.stderr, warning)
    settings = RunSettings(provider=route.provider, model=route.model,
                           budget_tokens=cfg.settings.budget_tokens,
                           reply_grace_s=cfg.settings.reply_grace_s,
                           custom_host=route.custom_host)  # fmt: skip

    async def body(send: Any, lost: asyncio.Event, transport_ms: float) -> Outcome:
        router.bind(send, link.timing)  # replies to `stop` go out through the session's send
        acts.bind(send)
        run = LiveRun(exchange, live, switch, send)
        run.install()  # first: a stop from here on ends a pending arm wait and disarms
        try:
            if wants_live:
                verdict = await arm_live(run, link.authed.result(), tap, clock=cfg.clock, timing=link.timing,
                                         app=found.bundle_id)  # fmt: skip
                if verdict.text is not None:
                    _line(cfg.stderr, verdict.text)
                armed_header = live_text.header(RUN_AGENT.name, found.name, private=args.private)
                # Live only if still armed: the tap check right after arming may already have stopped the run.
                _line(cfg.stdout, armed_header if verdict.armed and live.armed else rehearsal_header)
            io = TurnIO(send=send, inbox=inbox, lost=lost, clock=cfg.clock, timing=link.timing,
                        out=lambda s: _line(cfg.stdout, s), err=lambda s: _line(cfg.stderr, s))  # fmt: skip
            outcome = await run_tracked(switch, ready.agent.id, run_turn(ready, args.task, io, settings))
        except BaseException:
            run.finish("error")
            raise
        run.finish("quit")
        return outcome

    try:
        return emit(cfg, await link.main(body))
    finally:
        await ready.aclose()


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
