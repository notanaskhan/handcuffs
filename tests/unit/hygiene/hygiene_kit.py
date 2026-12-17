"""Temp git repos and a checked runner for the F174 hygiene tests. Offline: only the local `git` binary.

Canary text is assembled at run time (`USERS`, `PRIV`, `AT` and random suffixes), so no test source holds a
whole canary. Every run goes through `Kit.run`, which checks the output never holds a registered value
(contract test step 3).

Random parts come from `CANARY_ALPHABET`: uppercase letters, no hex digit (A-F), no digit, no `X`. The
tool's output (summary text, commit ids, fps, counts, the tests' lowercase paths) holds none of them, apart
from the `R` of an exception name in `internal error (RuntimeError)`, which no canary's fixed text sits
next to. So a 6-character window holding a random character can only be in the output if the value leaked,
and the check stays exact. With lowercase+digits, `side.t` (`o.utside.` + a random `t`) matched the printed
path `side.txt` about one build in 36; xdist builds the module world once per worker, so runs flaked.
`X` is left out so a random run can't spell the `xxx` placeholder the detectors skip.
"""

import contextlib
import io
import os
import re
import secrets
import string
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from hc.cli.hygiene import cli, rules

AT = "@"
USERS = "/" + "Users/"
PRIV = "/" + "private/"
NOREPLY = "1234567+tester" + AT + "users.noreply.github.com"
CANARY_ALPHABET = "".join(c for c in string.ascii_uppercase if c not in "ABCDEFX")
_LINE = re.compile(
    r"^(?:allowed  )?(?P<rule>[a-z]+\.[a-z]+)  (?P<where>[0-9a-f]{12}|worktree|ref)"
    r"  (?P<path>.*):(?P<line>\d+)  fp:(?P<fp>[0-9a-f]{12})(?P<head>  \[head\])?$"
)


def rand(n: int = 20) -> str:
    return "".join(secrets.choice(CANARY_ALPHABET) for _ in range(n))


def git_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        HOME=str(home),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_AUTHOR_NAME="Tester",
        GIT_AUTHOR_EMAIL=NOREPLY,
        GIT_COMMITTER_NAME="Tester",
        GIT_COMMITTER_EMAIL=NOREPLY,
        GIT_AUTHOR_DATE="2026-01-01T00:00:00Z",
        GIT_COMMITTER_DATE="2026-01-01T00:00:00Z",
        GIT_TERMINAL_PROMPT="0",
    )
    env.pop("XDG_CONFIG_HOME", None)
    return env


class Repo:
    def __init__(self, path: Path, home: Path) -> None:
        self.path = path
        self.env = git_env(home)
        path.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str | bytes, stdin: bytes | None = None, env: dict[str, str] | None = None) -> str:
        done = subprocess.run(
            ["git", *args], cwd=self.path, env={**self.env, **(env or {})}, input=stdin, capture_output=True
        )
        assert done.returncode == 0, f"test git {args[0]!r} failed"
        return done.stdout.decode().strip()

    def write(self, rel: str, data: str | bytes) -> Path:
        target = self.path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data.encode() if isinstance(data, str) else data)
        return target

    def commit(
        self,
        message: str = "change",
        files: dict[str, str | bytes] | None = None,
        *,
        remove: tuple[str, ...] = (),
        author_email: str | None = None,
    ) -> str:
        for rel, data in (files or {}).items():
            self.write(rel, data)
        for rel in remove:
            self.git("rm", "-q", rel)
        self.git("add", "-A")
        env = {"GIT_AUTHOR_EMAIL": author_email} if author_email else None
        self.git("commit", "-q", "--allow-empty", "-m", message, env=env)
        return self.git("rev-parse", "HEAD")

    def blob(self, data: bytes) -> str:
        return self.git("hash-object", "-w", "--stdin", stdin=data)

    def index_add(self, mode: str, oid: str, path: str | bytes) -> None:
        """Stage an entry the filesystem may not hold (invalid UTF-8 names, gitlinks)."""
        raw = path.encode() if isinstance(path, str) else path
        self.git("update-index", "--add", "--cacheinfo", f"{mode},{oid},".encode() + raw)


@dataclass(frozen=True)
class Found:
    rule: str
    where: str
    path: str
    line: int
    fp: str
    head: bool


@dataclass(frozen=True)
class Run:
    code: int
    out: str

    def findings(self) -> list[Found]:
        found = []
        for text in self.out.splitlines():
            m = _LINE.match(text)
            if m and not text.startswith("allowed  "):
                found.append(
                    Found(m["rule"], m["where"], m["path"], int(m["line"]), m["fp"], bool(m["head"]))
                )
        return found

    def at(self, path: str) -> list[Found]:
        return [f for f in self.findings() if f.path == path]


class Kit:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.home = tmp / "home"
        self.home.mkdir(parents=True, exist_ok=True)
        self.values: list[str] = []

    def repo(self, name: str = "repo") -> Repo:
        return Repo(self.tmp / name, self.home)

    def canary(self, value: str) -> str:
        """Register a value the tool's output must never contain (not even 6 characters of it)."""
        self.values.append(value)
        return value

    def run(self, *argv: str, env: dict[str, str] | None = None, unset: tuple[str, ...] = ()) -> Run:
        out, err = io.StringIO(), io.StringIO()
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("HOME", str(self.home))
            mp.delenv("XDG_CONFIG_HOME", raising=False)
            for name in unset:
                mp.delenv(name, raising=False)
            for name, value in (env or {}).items():
                mp.setenv(name, value)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(list(argv))
        text = out.getvalue() + err.getvalue()
        self.check_clean(text)
        return Run(code, text)

    def check_clean(self, text: str) -> None:
        for value in self.values:
            for i in range(len(value) - 5):
                assert value[i : i + 6] not in text, "output holds part of a matched value"
        for bad in (str(self.tmp), str(self.tmp.resolve()), USERS, PRIV, str(Path.home())):
            assert bad not in text, "output holds an absolute local path"
        assert rules.Detectors().scan(text) == [], "the tool's own detectors flag its output"
