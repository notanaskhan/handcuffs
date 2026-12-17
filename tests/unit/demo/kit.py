"""F165 test kit: a temp home and repo, a fake runner (no real `open` or `ps`), snapshots and checksums."""

import hashlib
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from hc.cli.demo import apps, cli
from hc.cli.demo.layout import default_root

CHROME_APP = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


@dataclass
class FakeRunner:
    """Answers `ps` with `ps`, every `open` with `open_status`; records argv. Spawns nothing."""

    ps: str = ""
    open_status: int = 0
    calls: list[list[str]] = field(default_factory=list)

    def __call__(self, argv: list[str]) -> tuple[int, str]:
        apps.check_argv(argv)
        self.calls.append(list(argv))
        return (0, self.ps) if argv[0] == apps.PS else (self.open_status, "")

    @property
    def opens(self) -> list[list[str]]:
        return [c for c in self.calls if c[0] == apps.OPEN]


@dataclass
class Env:
    base: Path
    home: Path
    repo: Path
    root: Path
    lines: list[str] = field(default_factory=list)

    def run(self, *argv: str, runner: FakeRunner | None = None, answer: str | None = "y") -> int:
        self.lines.clear()
        self.runner = runner or FakeRunner()
        prompts: list[str] = []

        def ask(prompt: str) -> str | None:
            prompts.append(prompt)
            return answer

        self.prompts = prompts
        return cli.main(list(argv), runner=self.runner, ask=ask, home=str(self.home), repo=str(self.repo),
                        say=self.lines.append)  # fmt: skip

    def reset(self, **kw: object) -> int:
        return self.run("reset", "--live", **kw)  # type: ignore[arg-type]

    def clean(self, **kw: object) -> int:
        return self.run("clean", "--live", **kw)  # type: ignore[arg-type]


def make_env(tmp_path: Path) -> Env:
    base = Path(os.path.realpath(tmp_path))
    home = base / "home"
    (home / "Library" / "Application Support").mkdir(parents=True)
    repo = base / "repo"
    (repo / "app" / ".build" / "FixtureApp.app").mkdir(parents=True)
    return Env(base, home, repo, Path(default_root(str(home))))


def snapshot(top: Path) -> dict[str, tuple[int, int, str]]:
    """Every entry under `top` (not followed): mode, size and content checksum for files."""
    seen: dict[str, tuple[int, int, str]] = {}
    if not os.path.lexists(top):
        return seen
    for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
        for name in [*dirnames, *filenames]:
            path = Path(dirpath, name)
            info = path.lstat()
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if stat.S_ISREG(info.st_mode) else ""
            seen[str(path.relative_to(top))] = (info.st_mode, info.st_size, digest)
    return seen


def checksums(root: Path) -> dict[str, str]:
    return {k: v[2] for k, v in sorted(snapshot(root).items()) if v[2]}
