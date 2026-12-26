"""Step diagnostics log (web-act; human 2026-12-22: "see where they failed and why"): one JSON object per
planner step, re-plan and task end, local JSONL beside the timing log (~/Library/Logs/handcuffs), rotated
daily (`steps-YYYYMMDD.jsonl`, kept KEEP_DAYS, capped per day like timing).

What a line can hold: ids (agent, run, turn), integers, the verb, the bundle id, and closed values: the gate
outcome, gate rule ids (`family.name`), the dispatch event, the act status and reason, the re-plan cause and
the task end. Never text: no labels, values, titles, URLs, model or transcript text. Every field is typed and
checked against a closed set or a tight pattern (spaces, quotes, slashes and upper case never pass), and a bad
value drops that field's line, never raises into the run. Writing never breaks an action.
"""

import contextlib
import errno
import json
import os
import re
import secrets
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from hc.core.action import Verb
from hc.core.clock import Clock
from hc.core.ids import AgentId, TurnId
from hc.telemetry import files

DAILY_CAP_BYTES = 20 * 1024 * 1024
KEEP_DAYS = 14
_DATED = re.compile(r"steps-(\d{8})\.jsonl")
_RUN = re.compile(r"[0-9a-f]{16}")
_RULE = re.compile(r"[a-z_]{1,40}\.[a-z0-9_]{1,60}")
_BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")
_REASON = re.compile(r"[a-z_]{1,40}")
_TURN = re.compile(r"trn_[A-Za-z0-9]{1,64}")
_AGENT = re.compile(r"agt_[A-Za-z0-9_]{1,64}")
GATE = frozenset({"allow", "confirm_heads_up", "confirm_must", "deny", "rehearse"})
EVENTS = frozenset({"planned", "denied", "held", "ready", "acting"})
STATUSES = frozenset({"verified", "failed", "unverifiable", "refused", "no_answer"})
# pointer-click (v1.13, ADR 0071): act_result.via, the click-ladder rung that acted
VIAS = frozenset({"press", "ancestor_press", "select", "show_menu", "pick", "focus", "pointer"})
REPLANS = frozenset({"stale", "failed", "declined", "changed", "not_opened", "no_actions"})
ENDS = frozenset({"done", "partly", "could_not", "paused", "no_progress", "no_actions", "capped", "exit"})
ROLES = frozenset({"fast", "planner", "recovery"})  # ADR 0086 (hc.providers.roles)
# v1.24: the client's sub-cause of a `stale` refusal (hc.wire.cu.StaleWhy)
STALE_WHYS = frozenset({"front_changed", "app_at_point", "fingerprint_unjudged", "judged_gone_no_twin",
                        "twin_ambiguous", "facts_changed", "site_changed", "not_under", "moved",
                        "focus_changed"})  # fmt: skip
# v1.25 live map: a map action's closed facts (never a label, a value or typed text)
MAP_FIELDS = {"kind": frozenset({"click", "focus", "type", "key", "choose", "set", "slide", "hover", "drag"}),
              "expected": frozenset({"page", "menu", "control", "text", "search", "scroll", "any"}),
              "outcome": frozenset({"confirmed", "no_effect", "uncertain", "blocked"}),
              "effect": frozenset({"address", "title", "window", "dialog", "control", "text", "focus",
                                   "layout", "none"}),
              "route": frozenset({"click", "click_point2", "keys", "type", "drag"})}  # fmt: skip
# engine § 10.4 reflexes: the kind, how it ended, the list's confidence bucket (never a label or typed text)
REFLEX_KINDS = frozenset({"press", "press_item", "extreme", "focus", "type", "that", "back", "choose", "set",
                          "fill", "hover", "menu", "hover_menu", "drag"})  # fmt: skip
# R3 (plan § 10.7): the vision route's ends: no shot / crop, the model failed or found nothing, the hit test
# disagreed (never clicked), the click wasn't done or changed nothing
REFLEX_ENDS = frozenset({"done", "no_map", "no_target", "handed_over", "not_done", "unsure_effectful",
                         "scroll_failed", "too_many_tries", "stopped", "refused", "back_failed", "fill",
                         "option", "calendar", "no_item", "vision_no_shot", "vision_no_crop",
                         "vision_failed", "vision_none", "vision_disagrees", "vision_not_done",
                         "vision_effectful",
                         "vision_no_effect"})  # fmt: skip
# fix-actions: a step's confirmation card ending (hc.session.live_confirm.ASKED_ENDS)
ASKED = frozenset({"approved", "declined", "timeout", "stopped", "cancelled"})
BANNERS = frozenset({"reject", "close", "accept"})
REFLEX_MS = frozenset({"map", "choose", "scrolls", "total", "first_action", "vision"})
_ROLE = re.compile(r"AX[A-Za-z]{1,62}")
MAX_RULES = 8
# human 2026-12-26 (false spend asks): the gate's reasons, our own closed tokens (`money:press`, `floor:pay`,
# `note:always_confirm.close`, `keyword:spend:order`), never screen text: the gate only ever emits these
# (hc.safety.gate.REASON) and none carries a label, value or near text. Anything else is dropped.
_WHY = re.compile(r"[a-z0-9_.+\-]{1,40}(?::[a-z0-9_.+\-]{1,60}){0,3}")
MAX_WHY = 16
COUNT_MAX = 10**6


class Rejected(ValueError):
    """A field that isn't one of the closed values (its value is never in the message)."""


def new_run() -> str:
    return secrets.token_hex(8)


def _closed(value: object, allowed: frozenset[str], name: str) -> str | None:
    if value is None:
        return None
    if type(value) is not str or value not in allowed:
        raise Rejected(name)
    return value


def _match(value: object, pattern: re.Pattern[str], name: str) -> str:
    if type(value) is not str or not pattern.fullmatch(value):
        raise Rejected(name)
    return value


def _count(value: object, name: str) -> int:
    if type(value) is not int or not 0 <= value <= COUNT_MAX:
        raise Rejected(name)
    return value


def _why(reasons: Iterable[object]) -> list[str]:
    """The gate's closed reason ids, deduplicated and capped; a token that isn't one is dropped."""
    kept = (r for r in reasons if type(r) is str and _WHY.fullmatch(r))
    return list(dict.fromkeys(kept))[:MAX_WHY]


def _rules(rules: Iterable[object]) -> list[str]:
    out = [_match(r, _RULE, "rule") for r in rules]
    if len(out) > MAX_RULES:
        raise Rejected("rules")
    return out


class StepsLog:
    def __init__(self, directory: Path, clock: Clock, *, cap_bytes: int = DAILY_CAP_BYTES,
                 keep_days: int = KEEP_DAYS) -> None:  # fmt: skip
        self._dir = Path(directory)
        self._clock = clock
        self._cap = cap_bytes
        self._keep = keep_days
        self._lock = threading.Lock()
        self._fd: int | None = None
        self._fd_date: object = None
        self._size = 0

    def step(self, *, agent: AgentId, run: str, turn: TurnId | None, step: int, verb: Verb, app: str,
             gate: str | None, rules: Iterable[object], event: str | None, status: str | None,
             reason: str | None, via: str | None = None) -> None:  # fmt: skip
        """One planner line that went through the session (gate, then maybe the client)."""
        with contextlib.suppress(Rejected):
            if type(verb) is not Verb:
                raise Rejected("verb")
            self._write({
                "kind": "step", "agent": _match(str(agent), _AGENT, "agent"), "run": _match(run, _RUN, "run"),
                "turn": None if turn is None else _match(str(turn), _TURN, "turn"),
                "step": _count(step, "step"),
                "verb": verb.value, "app": _match(app, _BUNDLE, "app"), "gate": _closed(gate, GATE, "gate"),
                "rules": _rules(rules), "event": _closed(event, EVENTS, "event"),
                "status": _closed(status, STATUSES, "status"),
                "reason": None if reason is None else _match(reason, _REASON, "reason"),
                "via": _closed(via, VIAS, "via"),
            })  # fmt: skip

    def replan(self, *, agent: AgentId, run: str, why: str, turns: int) -> None:
        with contextlib.suppress(Rejected):
            self._write({"kind": "replan", "agent": _match(str(agent), _AGENT, "agent"),
                         "run": _match(run, _RUN, "run"), "why": _closed(why, REPLANS, "why"),
                         "turns": _count(turns, "turns")})  # fmt: skip

    def end(self, *, agent: AgentId, run: str, end: str, code: int, steps: int, turns: int) -> None:
        """The task's end: End's value, or no_progress / no_actions / capped, or `exit` with the exit code."""
        with contextlib.suppress(Rejected):
            self._write({"kind": "end", "agent": _match(str(agent), _AGENT, "agent"),
                         "run": _match(run, _RUN, "run"), "end": _closed(end, ENDS, "end"),
                         "code": _count(code, "code"), "steps": _count(steps, "steps"),
                         "turns": _count(turns, "turns")})  # fmt: skip

    def cu_step(
        self,
        *,
        agent: AgentId,
        run: str,
        step: int,
        member: str,
        gate: str | None,
        rules: Iterable[object],
        status: str | None,
        reason: str | None,
        ms: dict[str, int],
        stale_why: str | None = None,
        map: dict[str, str] | None = None,
        reasons: Iterable[object] = (),
        asked: str | None = None,
    ) -> None:
        """vision-core: one computer-use action: the member, the gate, the client's answer and its timings;
        v1.24: a `stale` refusal's closed sub-cause (`stale_why`, only when there is one); human 2026-12-26:
        the gate's closed reason ids (`why`, only when there are any), so a false ask is diagnosable;
        fix-actions: `asked`, how the step's card ended (approved, declined, timeout, stopped, cancelled)."""
        with contextlib.suppress(Rejected):
            why: dict[str, object] = {}
            if gate_why := _why(reasons):
                why["why"] = gate_why
            if asked is not None:  # fix-actions: the step's card and how it ended (closed values)
                why["asked"] = _closed(asked, ASKED, "asked")
            if stale_why is not None:
                why["stale_why"] = _closed(stale_why, STALE_WHYS, "stale_why")
            if map is not None:  # v1.25: the route, the target's role and the judged effect (closed values)
                why["map"] = {k: _match(v, _ROLE, k) if k == "role" else _closed(v, MAP_FIELDS[k], k)
                              for k, v in map.items() if k == "role" or k in MAP_FIELDS}  # fmt: skip
            self._write({"kind": "cu_step", **why, "agent": _match(str(agent), _AGENT, "agent"),
                         "run": _match(run, _RUN, "run"), "step": _count(step, "step"),
                         "member": _match(member, _REASON, "member"), "gate": _closed(gate, GATE, "gate"),
                         "rules": _rules(rules),
                         "status": None if status is None else _match(status, _REASON, "status"),
                         "reason": None if reason is None else _match(reason, _REASON, "reason"),
                         **{f"{_match(k, _REASON, 'ms')}_ms": _count(v, k)
                            for k, v in ms.items()}})  # fmt: skip

    def reflex(self, *, agent: AgentId, run: str, kind: str, end: str, confidence: float | None,
               outcome: str | None, banner: str | None, ms: dict[str, int]) -> None:  # fmt: skip
        """engine § 10.4: one reflex attempt: its kind, how it ended, the list's confidence as a bucket
        (high >= 0.8, medium >= 0.6, low; none without a list), the press's judged outcome, the consent
        choice and its timings. Closed values only."""
        with contextlib.suppress(Rejected):
            bucket = ("none" if confidence is None else "high" if confidence >= 0.8
                      else "medium" if confidence >= 0.6 else "low")  # fmt: skip
            self._write({"kind": "reflex", "agent": _match(str(agent), _AGENT, "agent"),
                         "run": _match(run, _RUN, "run"), "reflex": _closed(kind, REFLEX_KINDS, "reflex"),
                         "end": _closed(end, REFLEX_ENDS, "end"), "confidence": bucket,
                         "outcome": _closed(outcome, MAP_FIELDS["outcome"], "outcome"),
                         "banner": _closed(banner, BANNERS, "banner"),
                         **{f"{_closed(k, REFLEX_MS, 'ms')}_ms": _count(v, k)
                            for k, v in ms.items()}})  # fmt: skip

    def cu_end(self, *, agent: AgentId, run: str, counts: dict[str, int], role: str | None = None) -> None:
        """vision-core: one task's totals: turns, steps, first-action and model ms, tokens, est. cost
        (micro-USD); ADR 0086: the model role the task ended on (closed: fast, planner, recovery)."""
        with contextlib.suppress(Rejected):
            named = {} if role is None else {"role": _closed(role, ROLES, "role")}
            self._write({"kind": "cu_end", "agent": _match(str(agent), _AGENT, "agent"),
                         "run": _match(run, _RUN, "run"), **named,
                         **{_match(k, _REASON, "count"): _count(v, k)
                            for k, v in counts.items()}})  # fmt: skip

    def _write(self, record: dict[str, Any]) -> None:
        with self._lock:
            record["ts_ns"] = self._clock.monotonic_ns()
            text = json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
            line = (text + "\n").encode()
            try:
                fd = self._file()
                if self._size + len(line) > self._cap:
                    raise OSError(errno.EFBIG, "daily steps log cap reached")
                os.write(fd, line)
                self._size += len(line)
            except OSError:
                self._close()  # a diagnostics line is never worth breaking an action for

    def _file(self) -> int:
        today = self._clock.today()
        if self._fd is not None and self._fd_date == today:
            return self._fd
        self._close()
        dir_fd = files.open_dir(self._dir, frozenset({"handcuffs"}))
        try:
            files.prune(dir_fd, today, self._keep, _DATED)
            fd, size = files.open_file(dir_fd, f"steps-{today:%Y%m%d}.jsonl")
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


def beside(timing: object) -> StepsLog | None:
    """The steps log next to a run's real timing log; None for no log or a test recorder."""
    from hc.telemetry.timing import TimingLog

    if type(timing) is not TimingLog:
        return None
    return StepsLog(timing.directory, timing.clock)
