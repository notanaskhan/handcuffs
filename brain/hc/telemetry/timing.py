"""Timing log: one JSON object per span, local JSONL, rotated daily (plan.md section 4.4).

Spans carry ids, names and numbers only. Every field is typed or pattern-checked so prompts, screen text
and other prose can't ride along (patterns block prose, not every possible secret). Future fields are added
as typed numeric/bool keyword parameters, never free strings. ts_ns is per-boot monotonic time.
A timing log never breaks an action: I/O failures drop the span and are reported once per failure streak.
"""

import contextlib
import json
import math
import os
import re
import stat
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from hc.core.clock import Clock
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import require

SPANS = frozenset(
    {"stt_tail", "observe", "transport", "ttft", "inference", "parse", "gate", "dispatch", "app_response",
     "verify", "bring_forward", "feedback", "stop"}
)  # fmt: skip
_MODEL = re.compile(r"[A-Za-z0-9._:/@-]{1,100}")
_BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")
_OUTCOME = re.compile(r"[a-z_]{1,32}")
_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC


def default_dir() -> Path:
    return Path.home() / "Library/Logs/handcuffs"


def _stderr_once(err: OSError) -> None:
    print(
        f"handcuffs: timing log unavailable ({type(err).__name__}: {err.strerror}); spans dropped",
        file=sys.stderr,
    )


def _token(value: str | None, pattern: re.Pattern[str], field: str) -> None:
    if value is not None:
        require(value, str, field)
        if not pattern.fullmatch(value):
            raise ValueError(f"{field} must match {pattern.pattern} (ids and names only, never prose)")


class TimingLog:
    def __init__(
        self, directory: Path, clock: Clock, on_error: Callable[[OSError], None] = _stderr_once
    ) -> None:
        self._dir = Path(directory)
        self._clock = clock
        self._on_error = on_error
        self._lock = threading.Lock()
        self._fd: int | None = None
        self._fd_date: object = None
        self._failing = False

    def span(
        self,
        *,
        agent: AgentId,
        span: str,
        ms: float,
        turn: TurnId | None = None,
        step: int | None = None,
        action: ActionId | None = None,
        model: str | None = None,
        provider: str | None = None,
        app: str | None = None,
        outcome: str | None = None,
    ) -> None:
        require(agent, AgentId, "agent")
        if span not in SPANS:
            raise ValueError(f"unknown span {span!r}; allowed: {sorted(SPANS)}")
        require(ms, (int, float), "ms")
        try:
            finite = math.isfinite(ms)
        except OverflowError:  # an int too big for a float
            finite = False
        if not finite or ms < 0:
            raise ValueError("ms must be a finite number >= 0")
        if turn is not None:
            require(turn, TurnId, "turn")
        if step is not None:
            require(step, int, "step")
            if step < 0:
                raise ValueError("step must be >= 0")
        if action is not None:
            require(action, ActionId, "action")
        _token(model, _MODEL, "model")
        _token(provider, _MODEL, "provider")
        _token(app, _BUNDLE, "app")
        _token(outcome, _OUTCOME, "outcome")
        record: dict[str, object] = {"agent": str(agent), "span": span,
                                     "ms": ms, "turn": turn, "step": step, "action": action}  # fmt: skip
        record.update({k: v for k, v in (("model", model), ("provider", provider), ("app", app),
                                         ("outcome", outcome)) if v is not None})  # fmt: skip
        with self._lock:  # ts_ns read under the lock, so lines are in ts_ns order across threads
            record["ts_ns"] = self._clock.monotonic_ns()
            line = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()
            try:
                fd = self._file()
                os.write(fd, line)
            except OSError as err:
                self._close()
                if not self._failing:
                    self._failing = True
                    with contextlib.suppress(Exception):  # reporting must never break an action either
                        self._on_error(err)
                return
            self._failing = False

    def _file(self) -> int:
        today = self._clock.today()
        if self._fd is not None and self._fd_date == today:
            return self._fd
        self._close()
        if self._dir.is_symlink():
            raise OSError(40, "log directory is a symlink", str(self._dir))
        self._dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self._dir, stat.S_IRWXU)
        path = self._dir / f"timing-{today:%Y%m%d}.jsonl"
        fd = os.open(path, _FLAGS, 0o600)
        os.fchmod(fd, 0o600)
        self._fd, self._fd_date = fd, today
        return fd

    def _close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def close(self) -> None:
        with self._lock:
            self._close()

    def __enter__(self) -> TimingLog:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
