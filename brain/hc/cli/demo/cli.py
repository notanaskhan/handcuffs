"""`make demo` / `make demo-clean` (F165): `python -m hc.cli.demo {reset|clean} [--root PATH] [--live]`.

Order (contract §1.3): arguments, root guard, survey (manifest + entries), then with `--live` the process
preflight; then the plan is printed. Without `--live` that is all (a dry run: nothing written, nothing
run). With `--live`, a typed `y` at a tty, then the writes, then the app launches. Every refusal comes
before any write or launch. Exit codes: layout.OK .. layout.LAUNCH_FAILED (contract §1.4).
"""

import argparse
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NoReturn

from hc.cli.demo import apps, execute, plan
from hc.cli.demo.layout import (
    BAD_ARGS,
    FIXTURE_APP,
    NOT_CONFIRMED,
    OK,
    PREFLIGHT,
    UNSAFE,
    Refused,
    default_root,
    guard_root,
    tilde,
)

REPO = str(Path(__file__).resolve().parents[4])
PROMPT = {
    "reset": "Reset the handcuffs-demo folder and open FixtureApp, TextEdit and a separate Chrome with a "
    "throwaway profile? [y/N] ",
    "clean": "Remove everything make demo made in the handcuffs-demo folder? [y/N] ",
}

type Ask = Callable[[str], str | None]


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise Refused(BAD_ARGS, "bad arguments")  # argparse's message would echo the argument


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = _Parser(prog="demo", add_help=False, allow_abbrev=False)
    parser.add_argument("command", choices=("reset", "clean"))
    parser.add_argument("--root", default=None)
    parser.add_argument("--live", action="store_true")
    return parser.parse_args(argv)


def ask_tty(prompt: str) -> str | None:
    """The typed answer, or None without a tty or on EOF (no bypass: contract §1.3 step 7)."""
    if not sys.stdin.isatty():
        return None
    try:
        return input(prompt)
    except EOFError:
        return None


def answered_yes(answer: str | None) -> bool:
    return answer is not None and answer.strip().lower() in ("y", "yes")


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: apps.Run = apps.run,
    ask: Ask = ask_tty,
    home: str | None = None,
    repo: str = REPO,
    say: Callable[[str], None] | None = None,
) -> int:
    out = say or (lambda line: print(line, flush=True))
    try:
        return _main(argv, runner, ask, home, repo, out)
    except Refused as refused:
        print(f"demo: refused: {refused.message}", file=sys.stderr, flush=True)
        return refused.code
    except OSError:  # no path or OS text: the next reset recovers from any partial state (contract §3.5)
        print("demo: a file operation failed; nothing else was done. Run it again.", file=sys.stderr)
        return UNSAFE


def _main(argv: Sequence[str] | None, runner: apps.Run, ask: Ask, home: str | None, repo: str,
          out: Callable[[str], None]) -> int:  # fmt: skip
    args = _parse(argv)
    home = home if home is not None else os.environ.get("HOME", "")
    if not home or not os.path.isabs(home):
        raise Refused(UNSAFE, "HOME must be set to an absolute path")
    root = args.root if args.root is not None else default_root(home)
    state = guard_root(root, home, repo)
    found = plan.survey(state)
    try:
        return _act(args, found, runner, ask, home, repo, out)
    finally:
        if found.folder is not None:
            os.close(found.folder)


def _act(args: argparse.Namespace, found: plan.Survey, runner: apps.Run, ask: Ask, home: str, repo: str,
         out: Callable[[str], None]) -> int:  # fmt: skip
    root = found.state.root
    fixture_app = os.path.join(repo, FIXTURE_APP)
    if args.live:
        apps.preflight(apps.process_lines(runner), root, clean=args.command == "clean")
        if args.command == "reset" and not os.path.isdir(fixture_app):
            raise Refused(PREFLIGHT, "FixtureApp isn't built; run make fixture first")
    steps = (
        plan.reset_plan(found, fixture_app)
        if args.command == "reset"
        else plan.clean_plan(found, default_root=args.root is None)
    )
    shown = tilde(root, home)

    def describe(step: plan.Step) -> str:
        return plan.describe(step, root, shown)

    mode = "live" if args.live else "dry run: nothing is written or opened; add LIVE=1 to act"
    out(f"make demo {args.command} ({mode})")
    out(f"demo folder: {shown}")
    if found.doc_changed:
        out("note: the demo document changed since the last reset; it will be replaced")
    if not steps:
        out("nothing to clean")
        return OK
    prefix = "PLAN " if args.live else "DRY  "
    for step in steps:
        out(prefix + describe(step))
    if not args.live:
        return OK
    if not answered_yes(ask(PROMPT[args.command])):
        raise Refused(NOT_CONFIRMED, "not confirmed; nothing was done")
    execute.run_steps(steps, found, runner, out, describe)
    out("done")
    return OK
