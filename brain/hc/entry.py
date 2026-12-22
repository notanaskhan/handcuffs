"""The `hc` console script (batch A LOW). Deliberately light: it imports only the standard library, so a
Ctrl-C while the CLI is still importing (before its signal handlers exist) is caught here and exits 130 with
"hc: interrupted." instead of a raw KeyboardInterrupt traceback. Everything else is `hc.cli.main`."""

import sys
from collections.abc import Callable

EXIT_INTERRUPTED = 130  # hc.session.observe_text.EXIT_INTERRUPTED (not imported: that is what we guard)
INTERRUPTED = "hc: interrupted."  # hc.session.observe_text.INTERRUPTED


def _load() -> Callable[[], int]:
    from hc.cli import main

    return main


def main() -> int:
    try:
        return _load()()
    except KeyboardInterrupt:
        print(INTERRUPTED, file=sys.stderr, flush=True)
        return EXIT_INTERRUPTED


if __name__ == "__main__":  # F159: the app runs the bundled brain as `python -I -B -m hc.entry session`
    sys.exit(main())
