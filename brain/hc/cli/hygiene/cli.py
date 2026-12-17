"""`make hygiene` (F174): arguments, the run, the summary and exit codes (contract §1.4, §1.9).

Exit codes: 0 no findings left after the allow-list, 1 findings, 2 usage or setup error, 130 Ctrl-C,
141 broken pipe. No error path prints an exception's text, git's stderr, an argument or a path.
"""

import argparse
import contextlib
import os
import sys
import time
from collections.abc import Sequence
from typing import NoReturn

from hc.cli.hygiene import history, lists, report, rules, worktree
from hc.cli.hygiene.gitproc import Git, GitError, HygieneError
from hc.core import redact

FOUND, CLEAN, ERROR, INTERRUPTED, BROKEN_PIPE = 1, 0, 2, 130, 141
_PARTIAL_KEYS = "^(extensions\\.partialclone|remote\\..*\\.promisor)$"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise HygieneError("bad arguments")  # argparse's message would echo the argument


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = _Parser(
        prog="hygiene", description="Scan history, docs and fixtures; report, never print values."
    )
    parser.add_argument("--repo", default=".")
    parser.add_argument("--deny-list", default=None)
    parser.add_argument("--show-allowed", action="store_true")
    return parser.parse_args(argv)


def _preflight(git: Git) -> str:
    """The repo's top-level path. Refuses shallow and partial clones (their history is incomplete) and
    a repo with `info/grafts` (it rewrites parents, so history can hide commits)."""
    try:
        args = ["rev-parse", "--show-toplevel", "--is-shallow-repository", "--git-path", "info/grafts"]
        out = git.run(args)[1]
    except GitError:
        raise HygieneError("not a git repository (git rev-parse failed)") from None
    top, shallow, grafts = out.split(b"\n")[:3]
    if os.path.lexists(os.path.join(os.fsencode(git.repo), grafts)):
        raise HygieneError("info/grafts is present: history may be hidden; scan a clean clone instead")
    _, config = git.run(["config", "-z", "--get-regexp", _PARTIAL_KEYS], ok=(0, 1))
    partial = False
    for item in config.split(b"\0"):
        key, _, value = item.partition(b"\n")
        partial |= key == b"extensions.partialclone" or value.lower() in (b"true", b"yes", b"on", b"1")
    if shallow == b"true" or partial:
        raise HygieneError("shallow or partial clone: history is incomplete")
    return os.fsdecode(top)


def _scan(args: argparse.Namespace, out: list[str]) -> int:
    started = time.monotonic()
    with Git(args.repo) as git:
        git.repo = top = _preflight(git)
        files = worktree.list_files(git)
        names, names_note = lists.load_deny(args.deny_list, top, set(files))
        allow = lists.load_allow(top)
        det = rules.Detectors(env_values=redact.key_env_values(), names=rules.compile_names(names))
        coll = report.Collector(det)
        listing = history.list_history(git)
        check, cat = git.cat_file(False), git.cat_file(True)
        history.scan_history(git, check, cat, coll, listing)
        history.scan_refs(git, check, cat, coll, listing)
        tree = worktree.scan_worktree(top, files, coll, order=1 << 62)
    shown: list[report.Finding] = []
    allowed: list[report.Finding] = []
    for f in coll.results():
        (allowed if any(a.matches(f.rule, f.path, f.fp) for a in allow) else shown).append(f)
    out += [report.line(f) for f in shown]
    if args.show_allowed:
        out += [report.line(f, allowed=True) for f in allowed]
    out.append(
        f"hygiene: {len(listing.commits)} commits, {len(listing.first)} blobs ({coll.binary} binary, "
        f"{listing.gitlinks} gitlinks skipped), {tree.files} worktree files "
        f"({tree.not_regular} not regular), {time.monotonic() - started:.1f} s"
    )
    out.append(names_note)
    tail = ""
    if allowed:
        how = "listed" if args.show_allowed else "not shown"
        tail = f" ({len(allowed)} allowed by {lists.ALLOW_FILE}, {how})"
    out.append(f"{len(shown)} findings{tail}")
    return FOUND if shown else CLEAN


def _quiet_stdout() -> None:
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except Exception:  # OSError, or io.UnsupportedOperation from a stream without a file descriptor
        pass


def _say(stream_name: str, lines: list[str]) -> None:
    stream = getattr(sys, stream_name)
    for text in lines:
        stream.write(text + "\n")
    stream.flush()


def main(argv: Sequence[str] | None = None) -> int:
    try:
        out: list[str] = []
        try:
            code = _scan(_parse(argv), out)
        except HygieneError as err:
            _say("stderr", [f"hygiene: {err}"])
            return ERROR
        _say("stdout", out)
        return code
    except KeyboardInterrupt:
        return INTERRUPTED
    except BrokenPipeError:
        _quiet_stdout()
        return BROKEN_PIPE
    except SystemExit as done:  # --help
        return done.code if isinstance(done.code, int) else ERROR
    except Exception as err:
        with contextlib.suppress(Exception):
            _say("stderr", [f"hygiene: internal error ({type(err).__name__})"])
        return ERROR
