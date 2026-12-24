"""`hc session` (F101, ADR 0032): the brain of one menu-bar app session tree. Rehearsal only.

The menu-bar app spawns this with no arguments, no terminal (POSIX_SPAWN_SETSID; stdio on /dev/null) and two
inherited descriptors:
- HC_APP_FD: the app channel (an AF_UNIX stream socketpair end; hc.app.channel, hc.cli.app_io);
- HC_APP_STOP_FD: the read end of the app's stop line. The brain never reads it: it goes to the client with
  `pass_fds` and the link closes the brain's copy right after the spawn (hc.cli.link).
Both are validated, taken out of the environment and made non-inheritable first thing.

One tree = this brain + its one client. It runs `task`s one at a time (hc.cli.app_tasks, F180: one `result`
per task id, `progress` lines from the dispatcher's records; F185: a new task replaces the running one, a
task cancel and a client round trip, never a stop) through `hc.cli.task_body.run_one`, the same
body `hc run` uses (no second action path), and ends on any stop (the client's wire stop from the stop
line or the gesture, a channel `stop`, a signal, a lost client), on `bye`/EOF (the app quit or crashed), or on
a malformed channel line (exit 4). It then sends `ended{reason}` and exits: one stop per tree, like the
client's one-shot latch; the app spawns a fresh tree.

Live (F120, ADR 0058): never an argument and never a channel message. The app spawns a fresh tree for each
Live period with `HC_APP_LIVE=1` in its environment; `take_live` pops it (exactly "1", else Rehearsal) into
`SessionConfig.live_capable`. Such a tree arms once after the client's hello (hc.cli.app_live: F036's path, no
phrase), reports `mode: live`, and ends Live with the tree (any stop, a bye, a lost client, permission loss);
a refused arm reports `live_block` and ends `live_refused`. A Rehearsal tree reports what would keep Live off
(`live_block` from the tap mirror). G-B5/G-B6 still keep the phrase and the arming names out of this file.
Confirmations (F153, ADR 0053): an app tree has no terminal. Each task asks through the app's pop-up
(hc.app.prompter via hc.cli.app_tasks): the app's `confirm_view` / `confirm_reply` go to the running task's
prompter and nowhere else (never `listen`, `task` or a transcript). `Tree.live` and `Tree.act_sender` (F120)
are the Live tree's LiveState and act sender (guardrails G-L1/G-L2 replace F153's G-C6). Run text (planned
events carry screen text) is discarded here, never written anywhere (S-14); only the F180 progress feed's
fields and the pop-up's own card reach the app.

Push-to-talk (F102, ADR 0043): `listen` goes to the VoiceRelay (hc.app.voice), which relays it to the client
and statuses and transcripts back as `mic` / `heard`; [stt] is read once, at start. A press warms a route
WarmRoute holds for the next task for that app; `Tree.route` is the one place a tree gets its planner route;
only the app's `task` becomes a task (never a transcript). 1.15 `speaking` goes to EarlyPlan (ADR 0086).
"""

import asyncio
import contextlib
import fcntl
import os
import re
import stat
import sys
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
from typing import Any, Final

from hc.app import channel
from hc.app.confirm_messages import ConfirmReply, ConfirmView
from hc.app.voice import VoiceRelay
from hc.app.voice_messages import Heard, Mic
from hc.cli.app_io import AppIO
from hc.cli.app_live import TreeLive
from hc.cli.app_tasks import AppTasks
from hc.cli.host import host_bundle_ids
from hc.cli.link import Link, LinkConfig, emit
from hc.cli.spawn import DEFAULT_RUN_DIR, client_path
from hc.cli.task_body import route_for
from hc.cli.warm_route import WarmRoute
from hc.session import early_session, observe_once, planner_route, task_handoff, voice_support
from hc.session import run_text as text
from hc.session import session as session_module
from hc.session.confirm_types import AsyncClock
from hc.session.early_plan import EarlyPlan
from hc.session.observe_once import Outcome
from hc.session.profile_labels import session_labels
from hc.session.router import Router
from hc.session.run_once import RunSettings
from hc.session.session import RUN_AGENT
from hc.session.stop import StopSwitch, run_tracked
from hc.session.tap_watch import TapWatch

APP_FD_ENV: Final = "HC_APP_FD"
LIVE_ENV: Final = "HC_APP_LIVE"  # F120: the app's spawn-time Live marker (the only Live input of a tree)
STOP_FD_ENV: Final = "HC_APP_STOP_FD"
EXIT_USAGE: Final = 2
EXIT_CHANNEL: Final = 4
SPAN_APP: Final = "menu-bar-app"
USAGE: Final = "hc: usage: hc session (takes no arguments; the menu-bar app starts it)"
NEEDS_APP: Final = "hc: session needs the app (start it from the menu-bar app)"
STOP_LINE_BAD: Final = "hc: session: the app's stop line is unusable"
CHANNEL_BAD: Final = "hc: session: the app sent a malformed message; ending the session"
ROUTE_REFUSED: Final = "hc: the routing config couldn't be used"
_FD = re.compile(r"[0-9]{1,6}")


def _fd(value: str | None) -> int | None:
    if value is None or _FD.fullmatch(value) is None:
        return None
    fd = int(value)
    return fd if fd >= 3 else None


def take_live(environ: MutableMapping[str, str]) -> bool:
    """F120: the spawn's Live marker leaves the environment whatever its value (the client never inherits
    it); only exactly "1" is Live-capable."""
    return environ.pop(LIVE_ENV, None) == "1"


def take_fds(environ: MutableMapping[str, str]) -> tuple[int, int] | str:
    """(app fd, stop fd), or the fixed line to print. Both variables leave the environment either way."""
    app, stop = _fd(environ.pop(APP_FD_ENV, None)), _fd(environ.pop(STOP_FD_ENV, None))
    try:
        if app is None or not stat.S_ISSOCK(os.fstat(app).st_mode):
            return NEEDS_APP
        if stop is None or stop == app or not stat.S_ISFIFO(os.fstat(stop).st_mode):
            return STOP_LINE_BAD
        if fcntl.fcntl(stop, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY:
            return STOP_LINE_BAD
    except OSError:
        return NEEDS_APP if app is None else STOP_LINE_BAD
    os.set_inheritable(app, False)  # reaches nothing we spawn: the stop line goes on only through pass_fds
    os.set_inheritable(stop, False)
    return app, stop


@dataclass(kw_only=True)
class SessionConfig(LinkConfig):
    app_fd: int
    host: Callable[[], frozenset[str] | None] = host_bundle_ids
    settings: RunSettings = field(default_factory=RunSettings)  # tests inject a FakeProvider; the app never
    cache_dir: Any = None
    exit_now: Callable[[int], None] = field(default=os._exit, repr=False)  # the lifeline's hard exit
    lifeline_grace_s: float = 2.0
    # F102 test seams (never passed outside tests; tests/guardrails/test_route_factory.py): the planner route
    # factory (default `route_for`) and the routing.toml reader for the [stt] check (default `load_routing`).
    route_factory: Callable[[RunSettings, Any, Any, bool], Any] | None = field(default=None, repr=False)
    routing_loader: Callable[[], Any] | None = field(default=None, repr=False)
    drain_s: float = 0.5
    live_capable: bool = False  # F120: only session_main sets it, from take_live (guardrail G-L1b)
    arm_sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep, repr=False)  # F120 test seam
    confirm_clock: AsyncClock | None = field(default=None, repr=False)  # F153 test seam: the pop-up's clock


class Tree:
    """The tree's state: what the app is told, the one task slot, and why it ended."""

    def __init__(self, cfg: SessionConfig, switch: StopSwitch) -> None:
        self.cfg, self.switch = cfg, switch
        self.io: AppIO | None = None
        self.seq = 0
        self.tasks = AppTasks(
            switch, None, lambda line: _line(cfg.stderr, line), now_ns=cfg.clock.monotonic_ns
        )
        self.quit = asyncio.Event()
        self.error = False
        self.timing: Any = None  # the link's timing log, once the link exists
        loader = cfg.routing_loader
        voice = voice_support.voice_route(loader) if loader is not None else voice_support.voice_route()
        self.warm = WarmRoute(self.make_route, warm=self._warm_pool, issued=voice_support.pool_issued)
        self.early = EarlyPlan(cfg.clock, switch.is_stopped)  # ADR 0076: plan on the early transcript
        self.voice = VoiceRelay(mic=self._mic, heard=self._heard, route=voice,
                                stopped=self.ending, warm=self._warm,
                                span=self._span, now_ms=lambda: cfg.clock.monotonic_ns() / 1e6)  # fmt: skip
        self._closing: set[asyncio.Future[None]] = set()
        self.lives = TreeLive(switch, capable=cfg.live_capable, clock=cfg.clock, sleep=cfg.arm_sleep)
        self.tasks.live_feed = self.lives.capable
        self.tap: TapWatch | None = None
        self.serving = False  # the client said hello and the tree reported ready (tap blocks are meaningful)
        self.live_refused = False
        self._shown: tuple[channel.Phase, channel.AppInfo | None] = ("starting", None)

    def live(self) -> bool:
        """F120: the tree's Live state (False in a Rehearsal tree, before arming, after any end)."""
        return self.lives()

    def act_sender(self, link: Any) -> Any:
        """F120: the tree's one act sender in a Live-capable tree (built once the link exists), else None."""
        return self.lives.sender

    def act_line(self, line: str) -> None:
        """The act sender's lines go to the running task's progress feed; with no task, nowhere."""
        feed = self.tasks.feed
        if feed is not None:
            feed(line)

    def tap_changed(self) -> None:
        """TapWatch's state changed (F120): a Rehearsal tree that is serving re-reports its state."""
        if self.serving and not self.lives.capable:
            self.state(*self._shown)

    def _block(self) -> channel.LiveBlock | None:
        if self.lives.capable:
            return self.lives.block
        if self.serving and self.tap is not None and self.tap.state != "ok":
            return "stop_gesture"
        return None

    def ending(self) -> bool:
        """The run's real stop check, or a bye: nothing more is relayed (F102)."""
        return self.switch.is_stopped() or self.quit.is_set()

    def make_route(self) -> Any:
        factory = self.cfg.route_factory or route_for
        return factory(self.cfg.settings, self.cfg.clock, self.cfg.cache_dir, False)

    def route(self, app: str) -> Any:
        """The one place an app tree gets a task's planner route: the press's warmed one, else a fresh one."""
        taken = self.warm.take(app)
        route = taken if taken is not None else self.make_route()
        if not isinstance(route, Outcome) and not voice_support.pool_issued(route):
            closing = asyncio.ensure_future(route.aclose())
            self._closing.add(closing)
            closing.add_done_callback(self._closing.discard)
            return Outcome(text.EXIT_ROUTING, stderr=ROUTE_REFUSED)
        return route

    def _warm(self, app: str) -> None:
        self.warm.warm(app)
        self.early.warmed(self.warm.peek(app))

    def _warm_pool(self, route: Any, app: str) -> None:
        voice_support.warm_pool(route, agent=RUN_AGENT.id, app=app, timing=self.timing)

    def _mic(self, mic: Mic) -> None:
        if self.io is not None:
            self.io.send_mic(mic)

    def _heard(self, heard: Heard) -> None:
        self.early.heard(heard.final, heard.text)
        if self.io is not None:
            self.io.send_heard(heard)

    def _span(self, name: str, ms: float, outcome: str) -> None:
        if self.timing is not None:
            self.timing.span(agent=RUN_AGENT.id, span=name, ms=ms, outcome=outcome)

    def state(self, phase: channel.Phase, app: channel.AppInfo | None = None) -> None:
        self.seq += 1
        self._shown = (phase, app)
        if self.io is not None:
            mode: channel.Mode = "live" if self.live() else "rehearsal"
            held = session_labels(session_module.CLI_RUN_PROFILE, RUN_AGENT)  # F188 L3: the Session's own
            labels = channel.LabelsInfo(sends=held.sends is True, spends=held.spends is True)
            self.io.send_state(channel.State(seq=self.seq, phase=phase, mode=mode,
                                             agent_id=str(RUN_AGENT.id), agent_name=RUN_AGENT.name,
                                             app=app, live_block=self._block(), labels=labels))  # fmt: skip

    def on_message(self, message: channel.AppMessage) -> None:
        if isinstance(message, channel.Listen):
            self.early.listen(message.op)
            self.voice.listen(message)  # the relay refuses a start after a stop or a bye itself
        elif isinstance(message, channel.Speaking):
            self.early.spoke(message.on)  # app channel 1.15 (ADR 0086): no early action while Atlas talks
        elif isinstance(message, channel.Stop):
            self.switch.stop("button")
        elif isinstance(message, channel.Bye):
            self._quit()
        elif self.switch.stopped or self.quit.is_set():
            return  # nothing runs after a stop or a bye (M38)
        elif isinstance(message, channel.Task):
            self.tasks.accept(message, blocked=self.voice.blocks_task())  # F102 L2: not while the mic is open
        elif isinstance(message, ConfirmView | ConfirmReply):
            self.tasks.on_confirm(message)  # F153: only the running task's pop-up; never voice or a task

    def on_eof(self) -> None:
        self._quit()

    def on_error(self) -> None:
        self.error = True
        _line(self.cfg.stderr, CHANNEL_BAD)
        self.switch.stop("signal")

    def _quit(self) -> None:
        self.quit.set()
        if self.tasks.busy:
            self.switch.stop("signal")  # a running task ends with the app; the tree then ends as `quit`

    def reason(self) -> channel.EndReason:
        if self.error:
            return "error"
        if self.quit.is_set():
            return "quit"
        if self.live_refused and not self.switch.stopped:
            return "live_refused"
        if self.switch.stopped:
            return "peer_lost" if self.switch.source == "peer_lost" else "stopped"
        return "error"


async def _serve(tree: Tree, link: Link, router: Router, hosts: frozenset[str], send: Any,
                 lost: asyncio.Event) -> Outcome:  # fmt: skip
    """Tasks one at a time until `bye`/EOF (a normal end). A stop cancels this (run_tracked), including a
    replacement's client round trip (F185 O7). AppTasks.serve holds the loop (one running task,
    replaceable)."""
    can_cancel = "task_cancelled" in link.authed.result().types  # F185: else a replacement fails closed

    async def run(task: channel.Task) -> None:
        await tree.tasks.run(tree, link, router, hosts, task, send, lost)

    async def handoff(seq: int, start_ns: int, unwound: asyncio.Event) -> bool:
        return await task_handoff.handoff(send=send, acks=tree.tasks.acks, agent=str(RUN_AGENT.id), seq=seq,
                                          start_ns=start_ns, clock=tree.cfg.clock, timing=link.timing,
                                          app=tree.tasks.app, switch=tree.switch,
                                          client_ok=can_cancel, unwound=unwound)  # fmt: skip

    await tree.tasks.serve(tree.quit, run, handoff)
    return Outcome(0)


async def run_session(cfg: SessionConfig) -> int:
    switch = StopSwitch()
    tree = Tree(cfg, switch)
    loop = asyncio.get_running_loop()
    io = AppIO(cfg.app_fd, loop, on_message=tree.on_message, on_error=tree.on_error, on_eof=tree.on_eof,
               grace_s=cfg.lifeline_grace_s, exit_now=cfg.exit_now)  # fmt: skip
    tree.io = tree.tasks.io = io
    io.start()
    hosts = cfg.host()
    if hosts is None:
        return await _end(tree, Outcome(text.EXIT_SELF, stderr=text.HOST_UNKNOWN))
    tap = tree.tap = TapWatch(switch, live=tree.live, on_change=tree.tap_changed)  # F035 mirror; ends Live
    voice = voice_support.client_voice(tree.voice.client_status, tree.voice.client_transcript)
    router = Router(
        observe_once.Inbox(stopped=switch.is_stopped),
        switch,
        clock=cfg.clock,
        tap=tap,
        voice=voice,
        cancels=tree.tasks.acks,
        arming=tree.lives.exchange if tree.lives.capable else None,
    )
    link = Link(cfg, SPAN_APP, router.handle, switch, tap=tap,
                arming=tree.lives.exchange if tree.lives.capable else None)  # fmt: skip
    tree.timing = link.timing
    acts = tree.lives.build_sender(link, tree.act_line)  # F120: Live-capable trees only
    if acts is not None:
        router.acts, router.brings = acts.results, acts.bring_results
    tree.state("starting")

    async def body(send: Any, lost: asyncio.Event, transport_ms: float) -> Outcome:
        router.bind(send, link.timing)
        tree.early.bind(send, router.inbox, act=early_session.actor(tree, link, router, hosts, send))  # 0086

        async def to_client(utt: str, op: str) -> bool:
            await send(voice_support.listen_message(utt, op, cfg.clock.monotonic_ns()))
            return True

        tree.voice.bind(to_client, client_voice="listen_status" in link.authed.result().types)
        if acts is not None:
            acts.bind(send)
            acts.show_overlay("overlay" in link.authed.result().capabilities)
        try:
            if tree.lives.capable and not await tree.lives.arm(send, link.authed.result(), tap,
                                                               timing=link.timing):  # fmt: skip
                tree.live_refused = not switch.stopped
                if tree.live_refused:
                    tree.state("starting")  # carries the refused tree's live_block
                return Outcome(0)
            tree.serving = True
            tree.state("ready")
            outcome = await run_tracked(switch, RUN_AGENT.id, _serve(tree, link, router, hosts, send, lost))
        except BaseException:
            tree.lives.finish("error")
            raise
        tree.lives.finish("quit")
        return outcome

    if switch.stopped or tree.quit.is_set():  # a stop or bye that came before the client was even spawned
        link.close_unstarted()
        return await _end(tree, Outcome(0))
    return await _end(tree, await link.main(body))


async def _end(tree: Tree, outcome: Outcome) -> int:
    """`ended{reason}` (drained, bounded), then the exit code: 4 for a bad channel line, 0 for a quit, else
    the run's own outcome (15 stopped, 7 another brain holds the run dir, 5 no client, ...)."""
    reason = tree.reason()
    tree.tasks.abandon(outcome.code)  # a queued or unfinished task's result goes out before `ended` (F180)
    await tree.warm.aclose()  # F102: a held, unused route closes with the tree
    if tree.io is not None:
        tree.io.send_ended(reason)
        await tree.io.drain(tree.cfg.drain_s)
    if tree.error:
        return EXIT_CHANNEL
    if reason == "quit":
        return 0
    return emit(tree.cfg, outcome) if outcome.code else 0


def _line(stream: Any, line: str) -> None:
    with contextlib.suppress(OSError, ValueError):
        stream.write(line + "\n")
        stream.flush()


def session_main(args: list[str]) -> int:
    if args:
        print(USAGE, file=sys.stderr)
        return EXIT_USAGE
    fds = take_fds(os.environ)
    if isinstance(fds, str):
        print(fds, file=sys.stderr)
        return EXIT_USAGE
    app_fd, stop_fd = fds
    live = take_live(os.environ)  # F120: popped here, never inherited by the client
    cfg = SessionConfig(run_dir=DEFAULT_RUN_DIR, timing_dir=observe_once.default_timing_dir(),
                        client=client_path(os.environ), cache_dir=planner_route.DEFAULT_CACHE_DIR,
                        app_fd=app_fd, app_stop_fd=stop_fd, live_capable=live)  # fmt: skip
    return asyncio.run(run_session(cfg))
