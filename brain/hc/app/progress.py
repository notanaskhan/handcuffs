"""The app tree's progress feed (F180, ADR 0036): the session's `emit` callback for a task from the app.

The dispatcher (and `Session._refuse`) emit every event as a human line and then one JSON record. This feed
ignores the human lines, reads only records with exactly one of the two known key sets (pinned by
tests/contract/test_dispatcher_record_keys.py), and turns each into a `progress` message plus counts for the
task's `result` (hc.app.result). Nothing here changes what the gate decided or what the dispatcher did.

What crosses to the app per step: the verb, the event kind and the target element's own `label`. Never
`near`, `value`, typed text, other args, rule ids, refs or model text. The label is withheld (null) for a
secure field, for any redacting rule or redacted arg, for `launch`, and when the ref doesn't resolve.
launch-live: a launch step's `app` is the bundle id the gate resolved (`launch_bundle_id`), so the app names
the app being opened; without one it stays the task's app.

Which verbs are steps (Rev 2 R1): input verbs count as planned/denied; `find`, `wait`, `look`, `say` show a
line but don't count; `done` and `ask` show nothing (chrome-task: the question is the result's own
line, `result.question`); `ask` and `fail` are counted for the outcome.
A record this feed can't account for (`held`/`ready` in a Rehearsal tree, an unknown `would`, an unknown verb,
a bad id) is counted as `internal` and shown as nothing: the result then says failed, never done.

F120 (contract § 0.5): a Live tree's feed (`live=True`) also reads what a Live act emits. `acting` (the act
was written to the client) shows as `acting` and counts planned; `held` (a Live decision waiting for the
user's answer) shows as `asking` and counts a confirmation until an `acting` for the same action id
(approved). An act `result` (hc.session.act_send) other than verified/unverifiable, and a not-sent `denied`,
count that step as denied: it didn't happen. chrome-typing (app channel 1.8): a failed result for a step shown
as `acting` sends that step again (same number, verb and label) as `failed`, so the panel never keeps a check
on it. A bring result is ignored, and so is the bring-forward's own `acting`/`held`/`denied` record (verb
`bring_forward`, launch-live: it was counted `internal`, so every Live task that needed its app brought
forward ended "Something went wrong"). A Rehearsal feed is unchanged.

interact (human 2026-12-22): a read-only verb (look, find, wait, say) the session refused is shown as nothing
and counted as nothing: reading is never "not allowed". A step the session refused before the gate because
the app moved on (focus moved, stale target, plan stale, re-check failed, unreachable, no editable focus for
`put focus`) didn't happen: it shows as `failed` ("Couldn't …") and counts as an app failure, never as "not
allowed". `note` reads the run's own out/err lines (never shown, never sent) for the ending only: a planner
reply that was cut off, lines that didn't parse, prose lines that were skipped (hc.app.result).
"""

import contextlib
import dataclasses
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

from hc.act.dispatcher import REDACTING
from hc.app.channel import AGENT_ID, BUNDLE
from hc.app.task_messages import (
    ANSWER_MAX,
    APP_NAME_MAX,
    LABEL_MAX,
    QUESTION_MAX,
    STEP_MAX,
    VERBS,
    Kind,
    Progress,
)
from hc.core.action import READ_ONLY_VERBS, Verb
from hc.core.printable import safe_text
from hc.safety.focus_moved import FOCUS_MOVED, NO_FOCUS, RECHECK_FAILED, STALE_TARGET, UNREACHABLE
from hc.safety.hard_deny import launch_catalog
from hc.safety.intent import lookup
from hc.session.stale_lines import PLAN_STALE

BASE_KEYS: Final = frozenset({"event", "turn", "line_no", "action_id", "decision_id", "agent", "app", "verb",
                              "target", "args", "outcome", "would", "rule_ids"})  # fmt: skip
LAUNCH_KEYS: Final = BASE_KEYS | {"launch_bundle_id"}
FOCUS_VERB: Final = Verb.BRING_FORWARD.value  # the bring-forward's own dispatcher record (Live only)
INPUT_VERBS: Final = frozenset({"tap", "put", "keys", "scroll", "pick", "launch", "file", "integration"})
QUIET_VERBS: Final = frozenset({"done", "ask"})  # chrome-task: the question is the result's own line
RESULT_KEYS: Final = frozenset({"event", "action_id", "agent", "status", "reason", "act_us"})  # act_send
NOT_SENT_KEYS: Final = frozenset({"event", "action_id", "agent", "rule_ids", "outcome"})  # act_send._not_sent
YIELD_KEYS: Final = frozenset({"event", "agent", "app"})  # vision-p2: hc.cu.yield_wait.yield_record
DONE_STATUSES: Final = frozenset({"verified", "unverifiable"})
READ_ONLY: Final = frozenset(v.value for v in READ_ONLY_VERBS)
# interact: the session's own refusals of a step whose app moved on: the step didn't happen (not a denial)
NOT_DONE_RULES: Final = frozenset(
    {FOCUS_MOVED, RECHECK_FAILED, STALE_TARGET, UNREACHABLE, NO_FOCUS, PLAN_STALE}
)
CUT_OFF_ENDS: Final = frozenset({"provider", "truncated", "stream", "refused"})  # run_text._ENDED_AFTER kinds
_CUT_OFF_LINES = (
    " turn discarded: the p",
    " turn ended: the p",
)  # run_text DISCARD_* / _ENDED_AFTER, not internal
_PARSE_ERROR = " parse error, line "  # run_text.parse_error
_SKIPPED = re.compile(r" skipped ([0-9]{1,6}) non-action lines$")  # run_text.skipped_lines
WOULD: Final[dict[str, Kind]] = {"allow": "would_do", "confirm_must": "would_ask",
                                 "confirm_heads_up": "would_heads_up"}  # fmt: skip


@dataclass(slots=True)
class Counts:
    planned: int = 0
    denied: int = 0
    confirm: int = 0
    ask: int = 0
    fail: int = 0
    internal: int = 0
    shown: int = 0
    act_failed: int = 0  # F120: Live acts the client refused or failed (or never got); also counted denied
    question: str | None = None  # chrome-task: the last allowed `ask`'s text, escaped and capped (result 1.7)
    launch_failed: int = 0  # chrome-task: Live launches the client failed (also act_failed and denied)
    failed_app: str | None = None  # chrome-task: the last failed launch's catalog name (result 1.7 app_name)
    cut_off: int = 0  # interact: planner replies that stopped part way (provider, output limit, stream)
    unreadable: int = 0  # interact: planner lines that didn't parse, or prose lines that were skipped
    answer: str | None = None  # launch v0.1: the model's closing sentence, escaped and capped (result 1.13)


class ProgressFeed:
    """One per task. Call it with every emitted line; `bind` the session once it exists (for labels)."""

    def __init__(self, task_id: str, send: Callable[[Progress], None], *, live: bool = False) -> None:
        self.task_id, self._send, self._live = task_id, send, live
        self.counts = Counts()
        self._asking: set[str] = set()  # F120: held action ids not yet approved
        self._acted: set[str] = set()  # F120: action ids counted planned at `acting`
        self._shown: dict[str, Progress] = {}  # chrome-typing: action id -> its `acting` line
        self._launches: dict[str, str] = {}  # chrome-task: launch action id -> its bundle id
        self._resolver: Callable[[], Any] = lambda: None
        self._ctx: Callable[[], Any] = lambda: None
        self._muted = False

    def bind(self, session: Any) -> None:
        self._resolver = lambda: _step_view(session) or getattr(session, "resolver", None)
        self._ctx = lambda: getattr(session, "ctx", None)

    def mute(self) -> None:
        """F185 (TaskScope.cancel): nothing more is sent or counted; the counts so far stay for the result."""
        self._muted = True

    def note(self, line: str) -> None:
        """interact: one of the run's own out/err lines (fixed run_text templates). Only counted, for the
        ending; never shown, sent, stored or logged."""
        if self._muted or not isinstance(line, str):
            return
        c = self.counts
        if line.startswith("{"):
            with contextlib.suppress(ValueError):
                record = json.loads(line)
                if isinstance(record, dict) and record.get("event") == "turn_end" \
                        and record.get("end") in CUT_OFF_ENDS:  # fmt: skip
                    c.cut_off += 1
            return
        if any(mark in line for mark in _CUT_OFF_LINES):
            c.cut_off += 1
        elif _PARSE_ERROR in line:
            c.unreadable += 1
        elif (found := _SKIPPED.search(line)) is not None:
            c.unreadable += int(found.group(1))

    def asked(self, text: str) -> None:
        """v0.2: a vision `ask_user` question (hc.session.run_loop): the task ends needs_answer with it."""
        if not self._muted and isinstance(text, str) and text.strip():
            self.counts.ask += 1
            self.counts.question = safe_text(" ".join(text.split()), QUESTION_MAX) or None

    def answered(self, text: str) -> None:
        """launch v0.1: the task's closing sentence (hc.session.task_end), kept for the result's `answer`.
        Never shown as a step, stored or logged."""
        if not self._muted:
            self.counts.answer = _answer(text)

    def __call__(self, line: str) -> None:
        if self._muted or not line.startswith("{"):
            return  # a human line
        try:
            record = json.loads(line)
        except ValueError:
            return
        if not isinstance(record, dict):
            return
        keys = frozenset(record)
        if keys == YIELD_KEYS and record.get("event") == "yield":
            self._paused(record)
            return
        if self._live and self._act_record(record, keys):
            return
        if keys not in (BASE_KEYS, LAUNCH_KEYS):
            return
        if self._live and keys == BASE_KEYS and record.get("verb") == FOCUS_VERB:
            # launch-live: the bring-forward's own record is a focus move, not a step (never internal); a
            # denied one is still a step that couldn't run (security pass MEDIUM: a re-bring after a Yes)
            if record.get("event") == "denied":
                self.counts.denied += 1  # a gate denial ("not allowed"), not an app failure (chrome-typing)
            return
        self._record(record)

    def _act_record(self, record: dict[str, Any], keys: frozenset[str]) -> bool:
        """F120: an act's result, a not-sent act or a bring result (Live only). True when it was one."""
        if record.get("event") == "result" and keys in (RESULT_KEYS, RESULT_KEYS | {"journal"}):
            if record["status"] not in DONE_STATUSES:
                self.counts.denied += 1
                self.counts.act_failed += 1
                if record["action_id"] in self._acted:  # it was counted planned at `acting`
                    self._acted.discard(record["action_id"])
                    self.counts.planned -= 1
                bundle = self._launches.get(record["action_id"])
                if bundle is not None:  # chrome-task: a launch that failed, not a denial
                    self.counts.launch_failed += 1
                    self.counts.failed_app = self._app_name(bundle)
                self._failed(record["action_id"])
            elif isinstance(record["action_id"], str):
                self._shown.pop(record["action_id"], None)  # settled: a later result never re-sends it
            return True
        if record.get("event") == "denied" and keys == NOT_SENT_KEYS:
            self.counts.denied += 1
            self.counts.act_failed += 1
            return True
        return record.get("event") == "bring_forward_result"

    def _record(self, record: dict[str, Any]) -> None:
        c = self.counts
        verb, event = record["verb"], record["event"]
        app, agent = record["app"], record["agent"]
        ids_ok = isinstance(app, str) and BUNDLE.fullmatch(app) and isinstance(agent, str) \
            and AGENT_ID.fullmatch(agent)  # fmt: skip
        if verb not in VERBS or not ids_ok:
            c.internal += 1
            return
        kind: Kind
        rules = record["rule_ids"] if isinstance(record["rule_ids"], list) else []
        if event == "denied" and verb in READ_ONLY:
            return  # interact: reading, waiting or talking is never "not allowed" (and never a step)
        if event == "planned" and record["would"] in WOULD:
            kind = WOULD[record["would"]]
        elif event == "denied" and verb in INPUT_VERBS and rules and NOT_DONE_RULES.issuperset(rules):
            kind = (
                "failed"  # interact: the app moved on before the step; it didn't happen, nothing was denied
            )
        elif event == "denied":
            kind = "denied"
        elif self._live and event in ("acting", "held"):
            # chrome-task: a verb that is never input, held only because Live has no act for it, waits for
            # nothing: it is not a confirmation (the bar said "Asking you before: ask you something").
            waits = event == "held" and (verb in INPUT_VERBS or record["outcome"] != "allow")
            kind = "asking" if waits else "acting"
        else:  # held / ready / planned without a known `would`: impossible in a Rehearsal tree
            c.internal += 1
            return
        action_id = record["action_id"] if isinstance(record["action_id"], str) else ""
        if verb in INPUT_VERBS:
            if kind == "failed":
                c.denied += 1
                c.act_failed += 1
            elif kind == "denied":
                c.denied += 1
            elif kind != "asking":  # a held step counts once it is approved (its `acting`)
                c.planned += 1
                if kind == "acting":
                    self._acted.add(action_id)
                    if verb == "launch" and isinstance(record.get("launch_bundle_id"), str):
                        self._launches[action_id] = record["launch_bundle_id"]
        if kind == "asking":
            self._asking.add(action_id)
        elif kind == "acting" and action_id in self._asking:
            self._asking.discard(action_id)
            c.confirm -= 1  # the user approved the held step
        if kind in ("would_ask", "would_heads_up", "asking"):
            c.confirm += 1
        if verb == "ask":
            c.ask += 1
            c.question = _question(record) if kind != "denied" else None
        if verb == "fail":
            c.fail += 1
        if verb in QUIET_VERBS or c.shown >= STEP_MAX:
            return
        c.shown += 1
        launched = record.get("launch_bundle_id")
        if verb == "launch" and isinstance(launched, str) and BUNDLE.fullmatch(launched):
            app = launched  # launch-live: "Opening Google Chrome", not the task's own app
        progress = Progress(task=self.task_id, agent=agent, app=app, step=c.shown, verb=verb, kind=kind,
                            label=self._label(record))  # fmt: skip
        try:
            self._send(progress)
        except ValueError:
            c.internal += 1
            return
        if kind == "acting" and verb in INPUT_VERBS and action_id:
            self._shown[action_id] = progress

    def _paused(self, record: dict[str, Any]) -> None:
        """vision-p2: the computer-use loop yielded to the user: one `paused` line, never a counted step."""
        app, agent = record["app"], record["agent"]
        if not (isinstance(app, str) and BUNDLE.fullmatch(app) and isinstance(agent, str)
                and AGENT_ID.fullmatch(agent)):  # fmt: skip
            return
        step = min(STEP_MAX, self.counts.shown + 1)
        with contextlib.suppress(ValueError):
            self._send(Progress(task=self.task_id, agent=agent, app=app, step=step, verb="wait",
                                kind="paused", label=None))  # fmt: skip

    def _failed(self, action_id: object) -> None:
        """chrome-typing: the `acting` line of an act the app failed, sent again as `failed`."""
        shown = self._shown.pop(action_id, None) if isinstance(action_id, str) else None
        if shown is None:
            return
        try:
            self._send(dataclasses.replace(shown, kind="failed"))
        except ValueError:
            self.counts.internal += 1

    def _app_name(self, bundle: str) -> str | None:
        """The launched app's catalog name (escaped, capped), or None."""
        name = None
        with contextlib.suppress(Exception):
            found = launch_catalog(self._ctx()).by_bundle_fold(bundle)
            name = next((a.name for a in found if a.bundle_id.casefold() == bundle.casefold()), None)
        return safe_text(" ".join(name.split()), APP_NAME_MAX) or None if isinstance(name, str) else None

    def _label(self, record: dict[str, Any]) -> str | None:
        if record["verb"] == "launch" or not isinstance(record["target"], str):
            return None
        rule_ids, args = record["rule_ids"], record["args"]
        if not isinstance(rule_ids, list) or not isinstance(args, dict):
            return None
        if REDACTING.intersection(r for r in rule_ids if isinstance(r, str)):
            return None
        if any(isinstance(v, str) and v.startswith("<redacted") for v in args.values()):
            return None
        info = None
        with contextlib.suppress(Exception):
            info, ok = lookup(self._resolver(), "resolve", record["target"])
            if not ok:
                info = None
        if info is None or getattr(info, "secure", False) is not False:
            return None
        label = getattr(info, "label", None)
        if not isinstance(label, str) or not label:
            return None  # never `near`, `value` or `role`
        shown = safe_text(label, LABEL_MAX)
        return shown[:LABEL_MAX] or None


def _answer(text: object) -> str | None:
    """launch v0.1: the task's closing sentence (task_end `answer`), escaped and capped for the wire."""
    if not isinstance(text, str) or not text.strip():
        return None
    return safe_text(" ".join(text.split()), ANSWER_MAX) or None


def _question(record: dict[str, Any]) -> str | None:
    """The `ask` text from the dispatcher's record (escaped there), escaped and capped for the wire."""
    args = record["args"]
    text = args.get("text") if isinstance(args, dict) else None
    if not isinstance(text, str) or not text.strip() or text.startswith("<redacted"):
        return None
    return safe_text(" ".join(text.split()), QUESTION_MAX)


def _step_view(session: Any) -> Any:
    """vision-core: a computer-use step's own view (its hit-test label) while the context holds it."""
    view = getattr(getattr(session, "ctx", None), "resolver", None)
    return view if getattr(view, "cu_step", None) is not None else None
