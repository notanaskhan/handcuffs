"""Live harness test support: tools/live on the path, and a FakeEnv that answers each command from a handler.
Nothing here starts a process, touches a screen or posts input."""

import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).parents[3]
LIVE = ROOT / "tools/live"
if str(LIVE) not in sys.path:
    sys.path.insert(0, str(LIVE))

from hclive.env import Result  # noqa: E402

Handler = Callable[[list[str], str], Result | str | None]


def ok(text: str = "") -> Result:
    return Result(0, text.encode())


def fail(err: str = "boom", code: int = 1) -> Result:
    return Result(code, b"", err.encode())


@dataclass
class FakeEnv:
    """`handler(argv, stdin_text)`: a Result, a str (exit 0 with that stdout) or None (exit 1)."""

    handler: Handler = lambda argv, stdin: ""
    name: str = "fake"
    calls: list[tuple[list[str], str]] = field(default_factory=list)

    def run(self, argv: Sequence[str], *, timeout: float, stdin: bytes | None = None) -> Result:
        text = (stdin or b"").decode()
        self.calls.append((list(argv), text))
        got = self.handler(list(argv), text)
        if got is None:
            return fail()
        return ok(got) if isinstance(got, str) else got

    def scripts(self) -> list[str]:
        return [s for argv, s in self.calls if argv[:1] == ["/usr/bin/osascript"]]
