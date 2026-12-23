"""Timing log: one JSON object per span, local JSONL, rotated daily (plan.md section 4.4).

Spans carry ids, names and numbers only. Every field is typed or pattern-checked so prompts, screen text
and other prose can't ride along (patterns block prose, not every possible secret). Future fields are added
as typed numeric/bool keyword parameters, never free strings. ts_ns is per-boot monotonic time.
A timing log never breaks an action: I/O failures drop the span and are reported once per failure streak.
"""

import contextlib
import errno
import json
import math
import os
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from hc.core.clock import Clock
from hc.core.ids import ActionId, AgentId, TurnId
from hc.core.refs import require
from hc.core.spans import CostCounts
from hc.telemetry import files

SPANS = frozenset(
    {"stt_tail", "observe", "transport", "ttft", "inference", "parse", "gate", "dispatch", "app_response",
     "verify", "bring_forward", "feedback", "stop", "decision", "prompt", "warm", "probe_ttft", "probe",
     "cost", "decision_addressed", "decision_step_done", "decision_plan_stale", "decision_grant",
     "decision_return", "stt_request", "decision_cost", "arm", "confirm", "recheck", "bring_back",
     "ptt_start", "ptt_relay", "replace", "apps", "retarget"}
)  # fmt: skip
FOCUS_SPANS = frozenset({"bring_forward", "bring_back"})  # F053: they carry `focus_change`
COST_SPANS = frozenset({"cost", "decision_cost"})  # F116 planner calls, F151 decisions-model calls
# F089: `probe_ttft` and `probe` are the latency check's own spans (`hc check`), kept apart from real turns.
PROVIDERS = frozenset({"anthropic", "openai", "gemini", "openrouter", "ollama", "lmstudio", "vllm",
                       "whisper_cpp", "apple", "fake"})  # fmt: skip
OUTCOMES = frozenset({"allow", "confirm", "deny", "rehearse", "verified", "failed", "unverifiable", "refused",
                      "ok", "timeout", "cancelled", "error", "stopped",
                      "no_risk", "ask", "malformed", "yes", "no", "unsure", "done", "not_done", "fresh",
                      "stale", "heuristic", "offline", "armed", "skipped", "listed", "invalid",
                      "search", "send"})  # fmt: skip  # search/send: return.v1's answers (ADR 0071)
# F046's decision span: no_risk, ask, deny, timeout, malformed or error (never question or answer text).
# F092's decision_* spans: the model's answer, timeout, malformed, error, heuristic (no call) or offline.
# F036's arm span: armed, refused, timeout or stopped (never a client reason's text).
# The parse span: ok, error, or skipped (a prose or markup line, dropped quietly: hc.lang.prose).
# F191's apps span: listed, refused, timeout, invalid or skipped, with typed counts `apps` and `truncated`.
_MODEL = re.compile(r"[A-Za-z0-9._:/-]{1,100}")
_KEY_LIKE = re.compile(r"(?i:sk-|aiza|xox[abp]-|ghp_)|[A-Za-z0-9]{32,}")
_BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")
_STOP = re.compile(r"[A-Za-z_]{1,40}")
COUNT_MAX = 10**9
PROMPT_FIELDS = ("prompt_chars", "est_tokens", "trimmed_rows")
DAILY_CAP_BYTES = 50 * 1024 * 1024
KEEP_DAYS = 30


def default_dir() -> Path:
    return Path.home() / "Library/Logs/handcuffs"


def _stderr_once(err: OSError) -> None:
    print(f"handcuffs: timing log unavailable ({type(err).__name__}: {err.strerror}); spans dropped",
          file=sys.stderr)  # fmt: skip


def _model(value: str | None) -> None:
    """A model name, never a URL with credentials or anything shaped like an API key."""
    if value is None:
        return
    require(value, str, "model")
    if not _MODEL.fullmatch(value) or "//" in value or _KEY_LIKE.search(value):
        raise ValueError("model must be a plain model name (no URLs, no key-like strings)")


def check_model(value: str) -> None:
    """Public check for a model name, so callers can validate before work starts (F016)."""
    require(value, str, "model")
    _model(value)


def _ms(ms: object) -> None:
    require(ms, (int, float), "ms")
    try:
        finite = math.isfinite(ms)  # type: ignore[arg-type]
    except OverflowError:  # an int too big for a float
        finite = False
    if not finite or ms < 0:  # type: ignore[operator]
        raise ValueError("ms must be a finite number >= 0")


def _count(value: object, field: str) -> None:
    require(value, int, field)
    if not 0 <= value <= COUNT_MAX:  # type: ignore[operator]
        raise ValueError(f"{field} must be an int from 0 to {COUNT_MAX}")


@dataclass(frozen=True, slots=True, kw_only=True)
class PromptCounts:
    """Size of one planner prompt (F098), counts only: written as the `prompt` span by stream_turn.
    `ms` is the time spent rendering and trimming it."""

    chars: int
    est_tokens: int
    trimmed_rows: int
    ms: float

    def __post_init__(self) -> None:
        _count(self.chars, "chars")  # named attributes, not fields(): a subclass can't skip the checks
        _count(self.est_tokens, "est_tokens")
        _count(self.trimmed_rows, "trimmed_rows")
        _ms(self.ms)

    def fields(self) -> dict[str, int]:
        return {"prompt_chars": self.chars, "est_tokens": self.est_tokens, "trimmed_rows": self.trimmed_rows}


def _choice(value: str | None, allowed: frozenset[str], field: str) -> None:
    if value is not None:
        require(value, str, field)
        if value not in allowed:
            raise ValueError(f"{field} must be one of {sorted(allowed)}")


def _cost(span: str, ms: float, cost: object) -> None:
    """F116/F151: a cost span is an event (ms 0) with exactly one CostCounts; no other span carries one."""
    if span not in COST_SPANS:
        if cost is not None:
            raise ValueError("cost counts belong to the cost span only")
        return
    if type(cost) is not CostCounts:  # no subclasses or look-alikes
        raise TypeError("the cost span needs CostCounts")
    if ms != 0:
        raise ValueError("the cost span is an event: ms must be 0")


def _catalog(span: str, apps: object, truncated: object) -> None:
    """F191: `apps` (an entry count) and `truncated` (a bool) belong to the `apps` span only."""
    if apps is None and truncated is None:
        return
    if span != "apps":
        raise ValueError("catalog counts belong to the apps span only")
    if apps is not None:
        _count(apps, "apps")
    if truncated is not None and type(truncated) is not bool:
        raise TypeError("truncated must be a bool")


def _stop(span: str, stop: object) -> None:
    """chrome-task: the provider's closed stop name (or `cut_off`), on the inference span only."""
    if stop is None:
        return
    if span != "inference":
        raise ValueError("stop belongs to the inference span only")
    if type(stop) is not str or not _STOP.fullmatch(stop):
        raise ValueError("stop must be a closed stop name")


class TimingLog:
    """Rejected values never appear in error messages (they could be secrets)."""

    def __init__(
        self,
        directory: Path,
        clock: Clock,
        on_error: Callable[[OSError], None] = _stderr_once,
        cap_bytes: int = DAILY_CAP_BYTES,
        keep_days: int = KEEP_DAYS,
    ) -> None:
        self._dir = Path(directory)
        self._clock = clock
        self._on_error = on_error
        self._cap = cap_bytes
        self._keep_days = keep_days
        self._lock = threading.Lock()
        self._fd: int | None = None
        self._fd_date: object = None
        self._size = 0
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
        prompt_chars: int | None = None,
        est_tokens: int | None = None,
        trimmed_rows: int | None = None,
        cost: CostCounts | None = None,
        focus_change: bool | None = None,
        apps: int | None = None,
        truncated: bool | None = None,
        from_app: str | None = None,
        stop: str | None = None,
    ) -> None:
        require(agent, AgentId, "agent")
        _stop(span, stop)
        if from_app is not None:  # F193 D10: the app a move came from, on the retarget span only
            if span != "retarget":
                raise ValueError("from_app belongs to the retarget span only")
            if not isinstance(from_app, str) or not _BUNDLE.fullmatch(from_app):
                raise ValueError("from_app must be a bundle id")
        _catalog(span, apps, truncated)
        if focus_change is not None:  # F053: a typed bool, on the two focus spans only
            if type(focus_change) is not bool:
                raise TypeError("focus_change must be a bool")
            if span not in FOCUS_SPANS:
                raise ValueError("focus_change belongs to the bring_forward and bring_back spans only")
        if not isinstance(span, str) or span not in SPANS:
            raise ValueError(f"unknown span name; allowed: {sorted(SPANS)}")
        _ms(ms)
        if turn is not None:
            require(turn, TurnId, "turn")
        if step is not None:
            require(step, int, "step")
            if step < 0:
                raise ValueError("step must be >= 0")
        if action is not None:
            require(action, ActionId, "action")
        _model(model)
        _choice(provider, PROVIDERS, "provider")
        if app is not None:
            require(app, str, "app")
            if not _BUNDLE.fullmatch(app):
                raise ValueError("app must be a bundle id")
        _choice(outcome, OUTCOMES, "outcome")
        counts = dict(zip(PROMPT_FIELDS, (prompt_chars, est_tokens, trimmed_rows), strict=True))
        for name, value in counts.items():
            if value is not None:
                if span != "prompt":
                    raise ValueError("prompt counts belong to the prompt span only")
                _count(value, name)
        _cost(span, ms, cost)
        record: dict[str, object] = {"agent": str(agent), "span": span, "ms": ms, "turn": turn, "step": step,
                                     "action": action}  # fmt: skip
        record.update({k: v for k, v in (("model", model), ("provider", provider), ("app", app),
                                         ("outcome", outcome)) if v is not None})  # fmt: skip
        record.update({k: v for k, v in counts.items() if v is not None})
        if cost is not None:
            record.update(cost.fields())
        if focus_change is not None:
            record["focus_change"] = focus_change
        record.update({k: v for k, v in (("apps", apps), ("truncated", truncated)) if v is not None})
        if from_app is not None:
            record["from_app"] = from_app
        if stop is not None:
            record["stop"] = stop
        with self._lock:  # ts_ns read under the lock, so lines are in ts_ns order across threads
            record["ts_ns"] = self._clock.monotonic_ns()
            line = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()
            try:
                fd = self._file()
                if self._size + len(line) > self._cap:
                    raise OSError(errno.EFBIG, "daily timing log cap reached")
                os.write(fd, line)
                self._size += len(line)
            except OSError as err:
                if err.errno != errno.EFBIG:
                    self._close()
                if not self._failing:
                    self._failing = True
                    with contextlib.suppress(Exception):  # reporting must never break an action either
                        self._on_error(err)
                return
            self._failing = False

    @property
    def directory(self) -> Path:
        """web-act: where this log writes (the step diagnostics log sits beside it)."""
        return self._dir

    @property
    def clock(self) -> Clock:
        return self._clock

    def _file(self) -> int:
        today = self._clock.today()
        if self._fd is not None and self._fd_date == today:
            return self._fd
        self._close()
        dir_fd = files.open_dir(self._dir, frozenset({"handcuffs"}))
        try:
            files.prune(dir_fd, today, self._keep_days)
            fd, size = files.open_file(dir_fd, f"timing-{today:%Y%m%d}.jsonl")
        finally:
            files.close_quietly(dir_fd)
        self._fd, self._fd_date, self._size = fd, today, size
        return fd

    def _close(self) -> None:
        fd, self._fd = self._fd, None
        files.close_quietly(fd)

    def close(self) -> None:
        with self._lock:
            self._close()

    def __enter__(self) -> TimingLog:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
