"""Command-line entry point. Commands arrive with their features (F029 observe, F030 run).

Everything the CLI prints or logs goes through `hc.core.redact` (F087): its `hc` log handler carries the
scrub filter, and echoed user text is scrubbed before it is printed.
"""

import logging
import sys

from hc import __version__
from hc.core import redact


class _Stderr(logging.StreamHandler):  # type: ignore[type-arg]
    """Writes to whatever `sys.stderr` is at emit time (tests swap it)."""

    hc_cli = True

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stderr
        super().emit(record)


def setup_logging() -> None:
    """One scrubbed stderr handler on the `hc` logger, added once (warnings and up)."""
    logger = logging.getLogger("hc")
    if not any(getattr(handler, "hc_cli", False) for handler in logger.handlers):
        logger.addHandler(redact.install(_Stderr(sys.stderr)))
        logger.handlers[-1].setLevel(logging.WARNING)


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
