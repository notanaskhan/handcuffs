"""Per-task app-channel messages, brain → app (app channel v1.1, F180; protocol/app/app-channel.schema.json).

- `progress{task, agent, app, step, verb, kind, label}`: one line per planned or denied step of a bar task.
  `label` is the target element's own label (never `near`, values, typed text or model text), at most
  LABEL_MAX Unicode scalars, or null when withheld (hc.app.progress decides; ADR 0036).
- `result{task, agent, outcome, reason, planned, denied}`: exactly one per accepted task (hc.app.result).
  F185 (app channel 1.3): `reason` `replaced` goes with `outcome` `stopped` only.
  There is no free-text summary: the app builds every sentence from fixed templates (ADR 0036). The one
  exception (chrome-task, app channel 1.7): `question`, on the wire only with `cancelled` / `needs_answer`, is
  the planner's `ask` text, already escaped and capped by hc.core.printable (at most QUESTION_MAX scalars, no
  control or format character), so the user can answer it as a new task. Display only, never logged.
  Also 1.7: reasons `launch_failed` / `steps_failed` (steps the app failed, not gate denials) and `app_name`,
  only with `failed` / `launch_failed`: the launched app's catalog name (escaped, at most APP_NAME_MAX).
- launch v0.1 (app channel 1.13): `answer`, optional, only with done / partial: the model's closing sentence
  (what it found or did: "The Burj Khalifa is 828 m tall."), escaped and capped by hc.core.printable (at most
  ANSWER_MAX scalars). Model text, so untrusted: display (and speech) only, never logged, never a command.
- vision-p2 (app channel 1.11): progress kind `paused` (verb `wait`, label null): the computer-use loop
  yielded because the user is using the Mac; the app shows one fixed line until the next step.
- chrome-typing (app channel 1.8): progress kind `failed` repeats an `acting` step's number, verb and label
  when the app answered that act with anything but verified/unverifiable (the step didn't happen; it was not a
  gate denial). `steps_failed` may also go with `partial`: some steps ran, the others failed in the app.

Encoding refuses anything out of range (ValueError) instead of sending it; it never truncates.
"""

import re
from dataclasses import dataclass
from typing import Final, Literal, get_args

from hc.app.channel import AGENT_ID, BUNDLE, TASK_ID, encode_line

LABEL_MAX: Final = 80  # Unicode scalars (Python len), the same count the Swift codec uses
STEP_MAX: Final = 999
COUNT_MAX: Final = 999
QUESTION_MAX: Final = 200  # Unicode scalars (app channel 1.7)
ANSWER_MAX: Final = 400  # Unicode scalars (app channel 1.13 `answer`)
APP_NAME_MAX: Final = 80  # Unicode scalars (app channel 1.7 `app_name`)
# The schema's `field` pattern, negated: what a wire string may never hold.
_NOT_FIELD: Final = re.compile("[\u0000-\u001f\u007f-\u009f\u00ad\u061c\u180e\u200b-\u200f"
                               "\u2028-\u202e\u2060-\u206f\ufeff\ufff9-\ufffb]")  # fmt: skip

# F120: acting, asking; chrome-typing (1.8): failed, a Live step the app couldn't do (its `acting` step again)
# vision-p2 (1.11): paused, the computer-use loop yielded to the user's own input (verb wait, label null)
Kind = Literal["would_do", "would_ask", "would_heads_up", "denied", "acting", "asking", "failed", "paused"]
Outcome = Literal["done", "partial", "failed", "stopped", "cancelled"]
Reason = Literal[
    "confirm_unavailable", "needs_answer", "gave_up", "nothing_planned", "all_denied", "busy", "bad_task",
    "unknown_app", "not_trusted", "unreachable", "self_target", "no_planner", "planner_failed", "rules",
    "claimed", "client_lost", "vision", "internal", "declined", "confirm_timeout", "replaced",
    "launch_failed", "steps_failed", "no_window", "reply_cut_off", "reply_unreadable",
]  # fmt: skip
CARD_REASONS: Final = ("declined", "confirm_timeout")  # F153 (1.4): only with outcome `cancelled`
VERBS: Final = ("tap", "put", "keys", "scroll", "pick", "find", "launch", "wait", "look", "ask", "say",
                "done", "fail", "file", "integration")  # fmt: skip
KINDS: Final = ("would_do", "would_ask", "would_heads_up", "denied", "acting", "asking", "failed", "paused")
OUTCOMES: Final = ("done", "partial", "failed", "stopped", "cancelled")
REASONS: Final = get_args(Reason)


@dataclass(frozen=True, slots=True)
class Progress:
    task: str
    agent: str
    app: str
    step: int
    verb: str
    kind: Kind
    label: str | None


@dataclass(frozen=True, slots=True)
class Result:
    task: str
    agent: str
    outcome: Outcome
    reason: Reason | None
    planned: int
    denied: int
    question: str | None = None  # 1.7: only with cancelled / needs_answer
    app_name: str | None = None  # 1.7: only with failed / launch_failed
    answer: str | None = None  # 1.13: only with done / partial


def _ids(task: str, agent: str) -> None:
    if TASK_ID.fullmatch(task) is None:
        raise ValueError("invalid task id")
    if AGENT_ID.fullmatch(agent) is None:
        raise ValueError("invalid agent id")


def _int(value: object, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def encode_progress(p: Progress) -> bytes:
    _ids(p.task, p.agent)
    if BUNDLE.fullmatch(p.app) is None:
        raise ValueError("invalid bundle id")
    if not _int(p.step, 1, STEP_MAX) or p.verb not in VERBS or p.kind not in KINDS:
        raise ValueError("invalid progress")
    if p.label is not None and not (isinstance(p.label, str) and 1 <= len(p.label) <= LABEL_MAX):
        raise ValueError("invalid label")
    return encode_line("progress", {"task": p.task, "agent": p.agent, "app": p.app, "step": p.step,
                                    "verb": p.verb, "kind": p.kind, "label": p.label})  # fmt: skip


def encode_result(r: Result) -> bytes:
    _ids(r.task, r.agent)
    if r.outcome not in OUTCOMES or (r.reason is not None and r.reason not in REASONS):
        raise ValueError("invalid result")
    if r.reason in CARD_REASONS and r.outcome != "cancelled":
        raise ValueError("invalid result")
    if r.reason == "replaced" and r.outcome != "stopped":  # F185 (app channel 1.3): the schema's if/then
        raise ValueError("invalid result")
    if not _int(r.planned, 0, COUNT_MAX) or not _int(r.denied, 0, COUNT_MAX):
        raise ValueError("invalid counts")
    body: dict[str, object] = {"task": r.task, "agent": r.agent, "outcome": r.outcome, "reason": r.reason,
                               "planned": r.planned, "denied": r.denied}  # fmt: skip
    if r.question is not None:
        _question(r)
        body["question"] = r.question
    if r.app_name is not None:
        _app_name(r)
        body["app_name"] = r.app_name
    if r.answer is not None:
        _answer(r)
        body["answer"] = r.answer
    return encode_line("result", body)


def _answer(r: Result) -> None:
    """1.13 (launch v0.1): the closing sentence, only on done / partial, a non-empty `field` string."""
    if r.outcome not in ("done", "partial"):
        raise ValueError("invalid result")
    a = r.answer
    if not isinstance(a, str) or not 1 <= len(a) <= ANSWER_MAX or _NOT_FIELD.search(a) is not None:
        raise ValueError("invalid answer")


def _app_name(r: Result) -> None:
    """1.7: the app a failed launch meant (its catalog name), only on failed / launch_failed."""
    if (r.outcome, r.reason) != ("failed", "launch_failed"):
        raise ValueError("invalid result")
    name = r.app_name
    if not isinstance(name, str) or not 1 <= len(name) <= APP_NAME_MAX or _NOT_FIELD.search(name) is not None:
        raise ValueError("invalid app name")


def _question(r: Result) -> None:
    """1.7: the planner's question rides only on cancelled / needs_answer, as a non-empty `field` string."""
    if (r.outcome, r.reason) != ("cancelled", "needs_answer"):
        raise ValueError("invalid result")
    q = r.question
    if not isinstance(q, str) or not 1 <= len(q) <= QUESTION_MAX or _NOT_FIELD.search(q) is not None:
        raise ValueError("invalid question")
