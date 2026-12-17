"""F139 minimal launch bench: `make bench` (docs/sprints/F139.md, ADR 0026).

Synthetic, offline, on fakes: not a real-world benchmark. The offline guard (tests/offline_guard.py) is
installed before any hc module is imported, checked (patched by identity, and two TCP connects must raise
OfflineError) and removed afterwards; only its own install is undone, so an outer one (pytest's) stays.
A guard failure or a bad flag writes nothing. There is no --live flag and no mode switch: Rehearsal on fakes.
"""

import argparse
import socket
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "brain", ROOT / "tests", ROOT / "bench"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import offline_guard  # noqa: E402  (tests/offline_guard.py; imports no hc module)

GUARD_OFF = "hc bench: offline guard not active"


def _bounded(low: int, high: int) -> object:
    def check(text: str) -> int:
        value = int(text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"must be {low}-{high}")
        return value

    return check


def _directory(text: str) -> Path:
    path = Path(text)
    if not path.is_dir():
        raise argparse.ArgumentTypeError("must be an existing directory")
    return path


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="bench/launch.py", description="F139 synthetic offline launch bench"
    )
    parser.add_argument("--rounds", type=_bounded(1, 100), default=20, help="TTFT rounds per profile and run")
    parser.add_argument(
        "--samples", type=_bounded(1, 100), default=20, help="stop samples and dispatch pairs"
    )
    parser.add_argument("--runs", type=_bounded(1, 5), default=3, help="wall-clock runs (best of N)")
    parser.add_argument("--out", type=_directory, default=ROOT / "bench" / "results")
    parser.add_argument("--report-preinstall-modules", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def _connect_refused(attempt: object) -> bool:
    """True only if the attempt raises OfflineError (a refused or reached port proves nothing)."""
    try:
        attempt()  # type: ignore[operator]
    except offline_guard.OfflineError:
        return True
    except OSError:
        return False
    return False


def _raw_connect() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.connect(("127.0.0.1", 9))
    finally:
        sock.close()


def guard_on() -> bool:
    if not offline_guard.active():
        return False
    return _connect_refused(
        lambda: socket.create_connection(("127.0.0.1", 9), timeout=0.2)
    ) and _connect_refused(_raw_connect)


def main(argv: Sequence[str] | None = None, _hooks: object = None) -> int:
    try:
        args = parse_args(argv)
    except SystemExit as err:
        return int(err.code or 0) if isinstance(err.code, int) else 2
    if args.report_preinstall_modules:
        loaded = sorted(name for name in sys.modules if name == "hc" or name.startswith("hc."))
        print(f"preinstall hc modules: {len(loaded)}")
    token = offline_guard.install()
    try:
        if not guard_on():
            print(GUARD_OFF, file=sys.stderr)
            return 1
        print("offline guard: on")
        from launchbench import runner  # only now: hc and the fakes load with the guard on

        settings = runner.Settings(rounds=args.rounds, samples=args.samples, runs=args.runs, out=args.out,
                                   root=ROOT, features=ROOT / "docs" / "features.json")  # fmt: skip
        return runner.run(settings, _hooks)  # type: ignore[arg-type]
    finally:
        offline_guard.uninstall(token)


if __name__ == "__main__":
    sys.exit(main())
