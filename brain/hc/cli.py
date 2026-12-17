"""Command-line entry point. Commands arrive with their features (F029 observe, F030 run)."""

import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from hc import __version__
from hc.core.clock import Clock
from hc.server.server import BrainServer, SessionEvent
from hc.session.tickets_wiring import TicketWiring, ticket_wiring


def build_server(
    run_dir: Path,
    token: str,
    *,
    handler: Callable[[Any], Awaitable[None]],  # a wire Message; cli may not import hc.wire
    clock: Clock,
    on_session: Callable[[SessionEvent], None] | None = None,
) -> tuple[BrainServer, TicketWiring]:
    """The brain's server with safety's per-session ticket keys wired in (F037, ADR 0003/0009).

    The server gets only the key provider; a disconnect drops the key before the caller's own hook runs.
    The returned wiring's issuer goes to the dispatcher (F030).
    """
    wiring = ticket_wiring()

    def session_event(event: SessionEvent) -> None:
        wiring.on_session(event)
        if on_session is not None:
            on_session(event)

    server = BrainServer(
        run_dir, token, wiring.rotate_key, handler=handler, clock=clock, on_session=session_event
    )
    return server, wiring


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in ([], ["--version"]):
        print(f"hc {__version__} (handcuffs) — no commands yet; Rehearsal is the default when they land")
        return 0
    print(f"hc: unknown command {args[0]!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
