"""Command-line entry point. Commands arrive with their features (F029 observe, F030 run).

Everything the CLI prints, logs or dumps on a crash goes through `hc.core.redact` (F087):
`setup_logging()` puts one scrubbed stderr handler on the root logger (so `hc.*`, `py.warnings` and
`asyncio` records all pass through it), puts the scrub filter on every handler already on root, `hc`
and its child loggers, captures warnings into logging, and installs `sys.excepthook` and
`threading.excepthook` replacements that scrub the whole formatted exception (chained causes and notes
included). Echoed user text is scrubbed before it is printed. Handlers added after setup are not covered:
add them with `redact.install(handler)`.

A scrubbing `sys.unraisablehook` is installed too (F087 re-check, F030), so an exception Python can't
raise (a finaliser, a garbage-collected generator) is dumped scrubbed like any other crash.

Commands (Rev 2 item 7 layout): `hc observe` (F029, cli/observe_cmd.py), `hc run` (F030,
cli/run_cmd.py) and `hc check` (F089, cli/check_cmd.py); the client link they share is cli/link.py,
spawning and trust cli/spawn.py, the host-app lookup cli/host.py and the server with its ticket keys
cli/serve.py. This package is the only place allowed to spawn processes; it imports only hc.session,
hc.server and hc.core (plan.md 2.1).
"""

import logging
import sys
import threading
import traceback
from types import TracebackType
from typing import Any

from hc import __version__
from hc.cli.check_cmd import check_main
from hc.cli.observe_cmd import ObserveConfig as ObserveConfig
from hc.cli.observe_cmd import observe_main
from hc.cli.observe_cmd import run_observe as run_observe
from hc.cli.run_cmd import RunConfig as RunConfig
from hc.cli.run_cmd import run_main
from hc.cli.run_cmd import run_task as run_task
from hc.cli.serve import build_server as build_server  # F037 server + ticket-key wiring (re-exported)
from hc.cli.session_cmd import session_main
from hc.cli.spawn import CLIENT_CANDIDATES as CLIENT_CANDIDATES
from hc.cli.spawn import client_env as client_env
from hc.cli.spawn import client_path as client_path
from hc.cli.spawn import spawn_client as spawn_client
from hc.cli.spawn import start_client as start_client
from hc.cli.spawn import trusted_client as trusted_client
from hc.core import redact


class _Stderr(logging.StreamHandler):  # type: ignore[type-arg]
    """Writes to whatever `sys.stderr` is at emit time (tests swap it)."""

    hc_cli = True

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stderr
        super().emit(record)


def _write_crash(header: str, kind: type[BaseException], value: BaseException | None,
                 tb: TracebackType | None) -> None:  # fmt: skip
    try:
        text = "".join(traceback.format_exception(kind, value, tb))
    except Exception:
        text = f"{kind.__name__}: [unprintable]\n"
    sys.stderr.write(redact.scrub_text(header + text))


def _excepthook(kind: type[BaseException], value: BaseException, tb: TracebackType | None) -> None:
    _write_crash("", kind, value, tb)


def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
    if args.exc_type is SystemExit:
        return  # as the default hook: a thread's SystemExit is silent
    name = args.thread.name if args.thread is not None else threading.get_ident()
    _write_crash(f"Exception in thread {name}:\n", args.exc_type, args.exc_value, args.exc_traceback)


def _unraisablehook(unraisable: Any) -> None:
    """Like the default hook, but the whole dump is scrubbed; the object is named by its type only."""
    message = getattr(unraisable, "err_msg", None) or "Exception ignored in"
    owner = getattr(unraisable, "object", None)
    where = f"{message}: <{type(owner).__name__}>\n" if owner is not None else f"{message}\n"
    kind = getattr(unraisable, "exc_type", None) or Exception
    _write_crash(where, kind, getattr(unraisable, "exc_value", None),
                 getattr(unraisable, "exc_traceback", None))  # fmt: skip


_excepthook.hc_scrub = True  # type: ignore[attr-defined]
_thread_excepthook.hc_scrub = True  # type: ignore[attr-defined]
_unraisablehook.hc_scrub = True  # type: ignore[attr-defined]


def _hc_loggers() -> list[logging.Logger]:
    named = list(logging.Logger.manager.loggerDict.items())
    children = [lg for name, lg in named if name.startswith("hc.") and isinstance(lg, logging.Logger)]
    return [logging.getLogger(), logging.getLogger("hc"), *children]


def setup_logging() -> None:
    """Scrub everything the process logs or dumps on a crash (see the module docstring). Idempotent."""
    root = logging.getLogger()
    if not any(getattr(handler, "hc_cli", False) for handler in root.handlers):
        root.addHandler(redact.install(_Stderr(sys.stderr), logging.WARNING))
    for logger in _hc_loggers():
        for handler in logger.handlers:
            redact.install(handler)
    logging.captureWarnings(True)  # `py.warnings` records propagate to the root handler
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook
    sys.unraisablehook = _unraisablehook


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["observe"]:
        return observe_main(args[1:])
    if args[:1] == ["run"]:
        return run_main(args[1:])
    if args[:1] == ["check"]:
        return check_main(args[1:])
    if args[:1] == ["session"]:  # F101: started by the menu-bar app only (ADR 0032)
        return session_main(args[1:])
    if args in ([], ["--version"]):
        print(
            f"hc {__version__} (handcuffs) — commands: observe, run (Rehearsal: nothing is posted), "
            "check, session (the menu-bar app's)"
        )
        return 0
    print(f"hc: unknown command {redact.scrub(args[0])!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
