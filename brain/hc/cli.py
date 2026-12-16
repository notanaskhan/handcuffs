"""Command-line entry point. Commands arrive with their features (F029 observe, F030 run)."""

import sys

from hc import __version__


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in ([], ["--version"]):
        print(f"hc {__version__} (handcuffs) — no commands yet; Rehearsal is the default when they land")
        return 0
    print(f"hc: unknown command {args[0]!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
