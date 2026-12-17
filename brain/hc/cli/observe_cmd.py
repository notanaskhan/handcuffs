"""`hc observe --app <name|bundle id>` (F029): the link (hc.cli.link) plus `hc.session.observe_once`."""

import asyncio
import os
import sys
from dataclasses import dataclass
from typing import Any

from hc.cli.link import Link, LinkConfig, emit
from hc.cli.spawn import DEFAULT_RUN_DIR, client_path
from hc.session import observe_once
from hc.session import observe_text as text
from hc.session.observe_once import OBSERVE_AGENT, Outcome, Target
from hc.session.router import Router
from hc.session.stop import StopSwitch, run_tracked
from hc.session.tap_watch import TapWatch


@dataclass(kw_only=True)
class ObserveConfig(LinkConfig):
    tag: str | None = None  # the fence tag; fresh per run unless a test injects one
    reply_grace_s: float = observe_once.REPLY_GRACE_S


async def run_observe(app: str, cfg: ObserveConfig) -> int:
    """`hc observe --app <app>` end to end; returns the exit code (hc.session.observe_text)."""
    target = observe_once.resolve_target(app)
    if isinstance(target, Outcome):
        return emit(cfg, target)
    found: Target = target
    switch = StopSwitch()  # F034: a wire stop is answered and cancels the observe wait
    tap = TapWatch(switch, live=lambda: False)  # F035: observe never arms; the tap is only mirrored
    router = Router(observe_once.Inbox(stopped=switch.is_stopped), switch, clock=cfg.clock, tap=tap)
    inbox = router.inbox
    link = Link(cfg, found.bundle_id, router.handle, switch, tap=tap)

    async def body(send: Any, lost: asyncio.Event, transport_ms: float) -> Outcome:
        router.bind(send, link.timing)  # replies to `stop` go out through the session's send
        work = observe_once.observe_once(send, found, inbox, lost, clock=cfg.clock, timing=link.timing,
                                         tag=cfg.tag or observe_once.fence_tag(), transport_ms=transport_ms,
                                         grace_s=cfg.reply_grace_s)  # fmt: skip
        return await run_tracked(switch, OBSERVE_AGENT.id, work)

    return emit(cfg, await link.main(body))


REPLAY_OFF = "--no-release-replay"


def observe_args(args: list[str]) -> tuple[str, bool] | None:
    """The app and whether the release replay runs (F033: `--no-release-replay`, at most once)."""
    if args.count(REPLAY_OFF) > 1:
        return None
    rest = [arg for arg in args if arg != REPLAY_OFF]
    app = app_arg(rest)
    return None if app is None else (app, REPLAY_OFF not in args)


def app_arg(args: list[str]) -> str | None:
    if len(args) == 2 and args[0] == "--app":
        value = args[1]
    elif len(args) == 1 and args[0].startswith("--app="):
        value = args[0].removeprefix("--app=")
    else:
        return None
    return value or None


def observe_main(args: list[str]) -> int:
    parsed = observe_args(args)
    if parsed is None:
        print(text.USAGE, file=sys.stderr)
        return text.EXIT_USAGE
    app, replay = parsed
    cfg = ObserveConfig(run_dir=DEFAULT_RUN_DIR, timing_dir=observe_once.default_timing_dir(),
                        client=client_path(os.environ), release_replay=replay)  # fmt: skip
    return asyncio.run(run_observe(app, cfg))
