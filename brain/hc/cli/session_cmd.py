"""`hc session` (F101, ADR 0032): the brain of one menu-bar app session tree. Rehearsal only.

The menu-bar app spawns this with no arguments, no terminal (POSIX_SPAWN_SETSID; stdio on /dev/null) and two
inherited descriptors:
- HC_APP_FD: the app channel (an AF_UNIX stream socketpair end; hc.app.channel, hc.cli.app_io);
- HC_APP_STOP_FD: the read end of the app's stop line. The brain never reads it: it goes to the client with
  `pass_fds` and the link closes the brain's copy right after the spawn (hc.cli.link).
Both are validated, taken out of the environment and made non-inheritable first thing.

One tree = this brain + its one client. It runs `task`s one at a time through `hc.cli.task_body.run_one`, the
same body `hc run` uses (no second action path), and ends on any stop (the client's wire stop from the stop
line or the gesture, a channel `stop`, a signal, a lost client), on `bye`/EOF (the app quit or crashed), or on
a malformed channel line (exit 4). It then sends `ended{reason}` and exits: one stop per tree, like the
client's one-shot latch; the app spawns a fresh tree.

No Live here: no arguments, no `live` anywhere, no phrase prompt (F036 lives in run_cmd.py only; G-B5/G-B6).
Confirmations: an app tree has no terminal; `AppTreePrompter` answers UNAVAILABLE (cancel) for every prompt,
for whoever wires a ConfirmQueue into this path (F068/F153). Run text (planned events carry screen text) is
discarded here, never sent to the app or written anywhere (S-14).
"""

import asyncio
import contextlib
import fcntl
import os
import re
import stat
import sys
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass, field
from typing import Any, Final

from hc.app import channel
from hc.cli.app_io import AppIO
from hc.cli.host import host_bundle_ids, ui_language
from hc.cli.link import Link, LinkConfig, emit
from hc.cli.spawn import DEFAULT_RUN_DIR, client_path
from hc.cli.task_body import route_for, run_one, settings_for
from hc.core.refs import AppRef
from hc.session import observe_once, planner_route
from hc.session import run_text as text
from hc.session.confirm_types import Answer, NoAnswer
from hc.session.observe_once import Outcome
from hc.session.router import Router
from hc.session.run_once import RunSettings, check_task
from hc.session.session import RUN_AGENT, build_session
from hc.session.stop import StopSwitch, run_tracked
from hc.session.tap_watch import TapWatch

APP_FD_ENV: Final = "HC_APP_FD"
STOP_FD_ENV: Final = "HC_APP_STOP_FD"
EXIT_USAGE: Final = 2
EXIT_CHANNEL: Final = 4
SPAN_APP: Final = "menu-bar-app"
USAGE: Final = "hc: usage: hc session (takes no arguments; the menu-bar app starts it)"
NEEDS_APP: Final = "hc: session needs the app (start it from the menu-bar app)"
STOP_LINE_BAD: Final = "hc: session: the app's stop line is unusable"
CHANNEL_BAD: Final = "hc: session: the app sent a malformed message; ending the session"
BUSY: Final = "hc: session busy"
_FD = re.compile(r"[0-9]{1,6}")


class AppTreePrompter:
    """An app tree has no terminal: every confirmation prompt is unanswered (cancel). Never opens a file."""

    async def ask(self, show: Callable[[int], str]) -> Answer:
        return NoAnswer.UNAVAILABLE


def _fd(value: str | None) -> int | None:
    if value is None or _FD.fullmatch(value) is None:
        return None
    fd = int(value)
    return fd if fd >= 3 else None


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
    language: Callable[[], str | None] = ui_language
    settings: RunSettings = field(default_factory=RunSettings)  # tests inject a FakeProvider; the app never
    cache_dir: Any = None
    exit_now: Callable[[int], None] = field(default=os._exit, repr=False)  # the lifeline's hard exit
    lifeline_grace_s: float = 2.0
    drain_s: float = 0.5


class Tree:
    """The tree's state: what the app is told, the one task slot, and why it ended."""

    def __init__(self, cfg: SessionConfig, switch: StopSwitch) -> None:
        self.cfg, self.switch = cfg, switch
        self.io: AppIO | None = None
        self.seq = 0
        self.queue: asyncio.Queue[channel.Task] = asyncio.Queue(maxsize=1)
        self.busy = False
        self.quit = asyncio.Event()
        self.error = False

    def state(self, phase: channel.Phase, app: channel.AppInfo | None = None) -> None:
        self.seq += 1
        if self.io is not None:
            self.io.send_state(channel.State(seq=self.seq, phase=phase, mode="rehearsal",
                                             agent_id=str(RUN_AGENT.id), agent_name=RUN_AGENT.name,
                                             app=app))  # fmt: skip

    def on_message(self, message: channel.AppMessage) -> None:
        if isinstance(message, channel.Stop):
            self.switch.stop("button")
        elif isinstance(message, channel.Bye):
            self._quit()
        elif self.switch.stopped or self.quit.is_set():
            return  # nothing runs after a stop or a bye (M38)
        elif self.busy:
            _line(self.cfg.stderr, BUSY)
        else:
            self.busy = True
            self.queue.put_nowait(message)

    def on_eof(self) -> None:
        self._quit()

    def on_error(self) -> None:
        self.error = True
        _line(self.cfg.stderr, CHANNEL_BAD)
        self.switch.stop("signal")

    def _quit(self) -> None:
        self.quit.set()
        if self.busy:
            self.switch.stop("signal")  # a running task ends with the app; the tree then ends as `quit`

    def reason(self) -> channel.EndReason:
        if self.error:
            return "error"
        if self.quit.is_set():
            return "quit"
        if self.switch.stopped:
            return "peer_lost" if self.switch.source == "peer_lost" else "stopped"
        return "error"


async def _serve(tree: Tree, link: Link, router: Router, hosts: frozenset[str], send: Any,
                 lost: asyncio.Event) -> Outcome:  # fmt: skip
    """Tasks one at a time until `bye`/EOF (a normal end). A stop cancels this (run_tracked)."""
    while True:
        getter = asyncio.ensure_future(tree.queue.get())
        quitter = asyncio.ensure_future(tree.quit.wait())
        try:
            done, _ = await asyncio.wait({getter, quitter}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for waiter in (getter, quitter):
                waiter.cancel()
        if getter not in done or tree.quit.is_set():  # a task and a bye in one read: the bye wins (M38)
            return Outcome(0)
        await _task(tree, link, router, hosts, getter.result(), send, lost)


async def _task(tree: Tree, link: Link, router: Router, hosts: frozenset[str], task: channel.Task,
                send: Any, lost: asyncio.Event) -> None:  # fmt: skip
    cfg, discard = tree.cfg, _discard
    try:
        target = check_task(task.text) or observe_once.resolve_target(task.app)
        if isinstance(target, Outcome):
            return
        route = route_for(cfg.settings, cfg.clock, cfg.cache_dir, False)
        if isinstance(route, Outcome):
            return
        session = build_session(target=AppRef(bundle_id=target.bundle_id, pid=None, name=target.name),
                                self_bundle_ids=hosts, emit=discard, tickets=link.issuer, clock=cfg.clock,
                                ui_language=cfg.language(), pool=route.pool, private=False,
                                stop=tree.switch, decisions=route.decisions,
                                timing=link.timing)  # fmt: skip
        if isinstance(session, Outcome):
            await route.aclose()
            return
        tree.state("working", channel.AppInfo(bundle_id=target.bundle_id, name=target.name))
        try:
            await run_one(session, task.text, settings_for(route, cfg.settings), switch=tree.switch,
                          send=send, inbox=router.inbox, lost=lost, clock=cfg.clock, timing=link.timing,
                          out=discard, err=discard)  # fmt: skip
        finally:
            await session.aclose()
    finally:
        tree.busy = False
        if not tree.switch.stopped:
            tree.state("ready")


async def run_session(cfg: SessionConfig) -> int:
    switch = StopSwitch()
    tree = Tree(cfg, switch)
    loop = asyncio.get_running_loop()
    io = AppIO(cfg.app_fd, loop, on_message=tree.on_message, on_error=tree.on_error, on_eof=tree.on_eof,
               grace_s=cfg.lifeline_grace_s, exit_now=cfg.exit_now)  # fmt: skip
    tree.io = io
    io.start()
    hosts = cfg.host()
    if hosts is None:
        return await _end(tree, Outcome(text.EXIT_SELF, stderr=text.HOST_UNKNOWN))
    tap = TapWatch(switch, live=lambda: False)  # F035 mirror; an app tree is never Live
    router = Router(observe_once.Inbox(stopped=switch.is_stopped), switch, clock=cfg.clock, tap=tap)
    link = Link(cfg, SPAN_APP, router.handle, switch, tap=tap)
    tree.state("starting")

    async def body(send: Any, lost: asyncio.Event, transport_ms: float) -> Outcome:
        router.bind(send, link.timing)
        tree.state("ready")
        return await run_tracked(switch, RUN_AGENT.id, _serve(tree, link, router, hosts, send, lost))

    if switch.stopped or tree.quit.is_set():  # a stop or bye that came before the client was even spawned
        link.close_unstarted()
        return await _end(tree, Outcome(0))
    return await _end(tree, await link.main(body))


async def _end(tree: Tree, outcome: Outcome) -> int:
    """`ended{reason}` (drained, bounded), then the exit code: 4 for a bad channel line, 0 for a quit, else
    the run's own outcome (15 stopped, 7 another brain holds the run dir, 5 no client, ...)."""
    reason = tree.reason()
    if tree.io is not None:
        tree.io.send_ended(reason)
        await tree.io.drain(tree.cfg.drain_s)
    if tree.error:
        return EXIT_CHANNEL
    if reason == "quit":
        return 0
    return emit(tree.cfg, outcome) if outcome.code else 0


def _discard(_: str) -> None:
    return None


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
    cfg = SessionConfig(run_dir=DEFAULT_RUN_DIR, timing_dir=observe_once.default_timing_dir(),
                        client=client_path(os.environ), cache_dir=planner_route.DEFAULT_CACHE_DIR,
                        app_fd=app_fd, app_stop_fd=stop_fd)  # fmt: skip
    return asyncio.run(run_session(cfg))
