"""Command-line entry point. Commands arrive with their features (F029 observe, F030 run).

Everything the CLI prints, logs or dumps on a crash goes through `hc.core.redact` (F087):
`setup_logging()` puts one scrubbed stderr handler on the root logger (so `hc.*`, `py.warnings` and
`asyncio` records all pass through it), puts the scrub filter on every handler already on root, `hc`
and its child loggers, captures warnings into logging, and installs `sys.excepthook` and
`threading.excepthook` replacements that scrub the whole formatted exception (chained causes and notes
included). Echoed user text is scrubbed before it is printed. Handlers added after setup are not covered:
add them with `redact.install(handler)`.
"""

import logging
import sys
import threading
import traceback
from types import TracebackType

from hc import __version__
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


_excepthook.hc_scrub = True  # type: ignore[attr-defined]
_thread_excepthook.hc_scrub = True  # type: ignore[attr-defined]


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


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    args = sys.argv[1:] if argv is None else argv
    if args in ([], ["--version"]):
        print(f"hc {__version__} (handcuffs) — no commands yet; Rehearsal is the default when they land")
        return 0
    print(f"hc: unknown command {redact.scrub(args[0])!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
