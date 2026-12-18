"""Hardened git processes for `make hygiene` (F174, contract §1.5, §1.6).

Every process: an argument list, `shell=False`, stderr to /dev/null (never echoed: it can hold absolute
paths), started from a cleaned environment with every inherited `GIT_*` variable removed. Fixed `-c` flags
stop a repo's config from running a program during the scan. `cat-file` requests are written by a thread
while the caller reads, so neither pipe can fill and deadlock.
"""

import contextlib
import os
import subprocess
import threading
from collections import Counter
from collections.abc import Iterator, Sequence
from types import TracebackType
from typing import IO

GIT_PROCESSES = 7  # rev-parse, config, ls-files, log, cat-file --batch-check, cat-file --batch, for-each-ref
MAX_BLOB = 5 * 1024 * 1024
STATS: dict[str, int] = {"spawns": 0}
REQUESTED: Counter[str] = Counter()  # object ids requested from `cat-file --batch` (performance guard)
SAFE_ARGS = (
    "--no-pager",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.quotepath=off",
    "-c",
    "log.showSignature=false",
    "-c",
    "core.pager=cat",
)
_SET_ENV = {
    "GIT_NO_REPLACE_OBJECTS": "1",
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_TERMINAL_PROMPT": "0",
}


class HygieneError(Exception):
    """A usage or setup error. The message is fixed text and never holds a scanned value or a path."""


class GitError(HygieneError):
    def __init__(self, sub: str, code: int | None) -> None:
        super().__init__(f"git {sub} failed (exit {code})")


def clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(_SET_ENV)
    return env


class Git:
    """Runs git in one repo; tracks its children so `close` (or leaving `with`) kills any still running."""

    def __init__(self, repo: str) -> None:
        self.repo = repo
        self.env = clean_env()
        self._live: list[subprocess.Popen[bytes]] = []

    def __enter__(self) -> Git:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close(kill=kind is not None)

    def popen(
        self, args: Sequence[str], *, stdin: int | IO[bytes] = subprocess.DEVNULL
    ) -> subprocess.Popen[bytes]:
        STATS["spawns"] += 1
        argv = ["git", "-C", self.repo, *SAFE_ARGS, *args]
        try:
            proc = subprocess.Popen(
                argv,
                stdin=stdin,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=self.env,
                shell=False,
                start_new_session=True,  # no controlling terminal (ADR 0046 addendum)
            )
        except FileNotFoundError:
            raise HygieneError("git not found") from None
        except OSError:
            raise HygieneError("git could not be started") from None
        self._live.append(proc)
        return proc

    def run(self, args: Sequence[str], ok: tuple[int, ...] = (0,)) -> tuple[int, bytes]:
        proc = self.popen(args)
        out, _ = proc.communicate()
        self._live.remove(proc)
        if proc.returncode not in ok:
            raise GitError(args[0], proc.returncode)
        return proc.returncode, out

    def cat_file(self, content: bool) -> CatFile:
        return CatFile(self, content)

    def close(self, kill: bool) -> None:
        for proc in self._live:
            if kill:
                proc.kill()
            else:
                if proc.stdin:
                    with contextlib.suppress(OSError):
                        proc.stdin.close()
                try:
                    proc.wait(timeout=10)
                    continue
                except subprocess.TimeoutExpired:
                    proc.kill()
            proc.wait()
        self._live.clear()


def _read_exact(stream: IO[bytes], size: int) -> bytes:
    parts, left = [], size
    while left:
        chunk = stream.read(left)
        if not chunk:
            raise GitError("cat-file", None)
        parts.append(chunk)
        left -= len(chunk)
    return b"".join(parts)


class CatFile:
    """One long-lived `cat-file --batch` (content) or `--batch-check` (type and size) process."""

    def __init__(self, git: Git, content: bool) -> None:
        self.content = content
        self.proc = git.popen(["cat-file", "--batch" if content else "--batch-check"], stdin=subprocess.PIPE)

    def read_many(self, ids: Sequence[str]) -> Iterator[tuple[str, str, int, bytes]]:
        """Yield (id, type, size, data) in request order; data is b"" for `--batch-check`."""
        if not ids:
            return
        assert self.proc.stdin is not None and self.proc.stdout is not None
        stdin, stdout = self.proc.stdin, self.proc.stdout
        if self.content:
            REQUESTED.update(ids)

        def feed() -> None:
            try:
                for oid in ids:
                    stdin.write(oid.encode("ascii") + b"\n")
                stdin.flush()
            except OSError, ValueError:
                pass  # the reader reports the failure

        writer = threading.Thread(target=feed, daemon=True)
        writer.start()
        for oid in ids:
            header = stdout.readline().split()
            if len(header) == 2 and header[1] == b"missing":
                raise HygieneError("an object is missing from the repository")
            if len(header) != 3:
                raise GitError("cat-file", self.proc.poll())
            size = int(header[2])
            data = b""
            if self.content:
                data = _read_exact(stdout, size)
                _read_exact(stdout, 1)
            yield oid, header[1].decode("ascii"), size, data
        writer.join()

    def one(self, oid: str) -> tuple[str, int, bytes]:
        [(_, kind, size, data)] = list(self.read_many([oid]))
        return kind, size, data
