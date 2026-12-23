"""Fixed messages and exit codes of `hc run` (F030 Rev 2 item 9). Nothing here echoes the task, screen text or
model text; names are the brain's own and escaped with `safe_text`. Codes 2-7 and 130 mean what they mean
for `hc observe` (hc.session.observe_text).

0 ok · 2 bad args or unknown app · 3 not trusted · 4 reach · 5 client failure · 6 no observation or session
lost · 7 another brain running · 8 host unresolved or self-target · 9 routing config · 10 rules · 11 provider
error or turn discarded · 12 claim conflict · (13 retired: --live refused before F036) · 14 private mode
refused · 15 stopped (a stop from the client: gesture, button or lost permission; F034. A lost client
stays 6) · 16 vision refused (F089: the model can't take images, or hasn't said it can) · 17 no window ·
18 --harness-confirm refused (not an attested live-harness VM; hc.cli.harness_vm) · 130 interrupted.
"""

import json

from hc.core.printable import safe_text
from hc.safety.focus_moved import FOCUS_MOVED as FOCUS_MOVED_RULE
from hc.safety.focus_moved import STALE_TARGET, UNREACHABLE
from hc.safety.labels import Labels
from hc.session import observe_text as observe
from hc.session.observe_once import Outcome

EXIT_OK = observe.EXIT_OK
EXIT_USAGE = observe.EXIT_USAGE
EXIT_SELF = 8
EXIT_ROUTING = 9
EXIT_RULES = 10
EXIT_TURN = 11
EXIT_CLAIM = 12
EXIT_PRIVATE = observe.EXIT_PRIVATE
EXIT_STOPPED = observe.EXIT_STOPPED
EXIT_VISION = 16  # F089
EXIT_NO_WINDOW = 17  # reach-any: no window came, even after the bring-forward asked the app to reopen
EXIT_HARNESS = 18  # live harness: --harness-confirm outside an attested harness VM (hc.cli.harness_vm)
EXIT_INTERRUPTED = observe.EXIT_INTERRUPTED
ON, OFF = "on (asks once)", "off"  # F188 D6: the labels line

USAGE = (
    'usage: hc run "<task>" --app <name or bundle id> [--private] [--live [--harness-confirm]] '
    "[--no-release-replay] [--ask-before-bring-forward]   (Rehearsal by default: nothing is posted)"
)
TASK_EMPTY = "hc: the task is empty."
TASK_TOO_LONG = "hc: the task is too long (at most {limit} characters)."
HOST_UNKNOWN = (
    "hc: run refused for safety: hc couldn't tell which app hosts this terminal (ssh, tmux or an unknown "
    "host), so the agent can't keep itself from typing into it. Run hc from Terminal or your editor's own "
    "terminal on this Mac."
)
SELF_TARGET = "hc: run refused for safety: that app is the one running hc (or hc's own client)."
RULES_BROKEN = "hc: the safety rules couldn't be loaded, so nothing can run. Reinstall hc."
CLAIM_CONFLICT = "hc: another agent is using that app right now."
INTERNAL = "hc: the turn stopped on an internal error; nothing from it was planned. Nothing was posted."
DISCARD_PROVIDER = "turn discarded: the planner failed mid-answer; nothing from it was planned."
DISCARD_TRUNCATED = "turn discarded: the planner's answer was cut off (output limit); nothing was planned."
DISCARD_STREAM = "turn discarded: the planner's stream was inconsistent; nothing from it was planned."
DISCARD_REFUSED = "turn discarded: the provider stopped (refused); nothing from it was planned."
# F066 (ADR 0054): lines run as they complete, so a stream that fails after n of them ran says so.
_ENDED_AFTER = {
    "provider": "turn ended: the planner failed mid-answer after {n} line(s) ran; nothing after that ran.",
    "truncated": "turn ended: the planner's answer was cut off (output limit) after {n} line(s) ran; nothing "
    "after that ran.",
    "stream": "turn ended: the planner's stream was inconsistent after {n} line(s) ran; nothing after that "
    "ran.",
    "refused": "turn ended: the provider stopped (refused) after {n} line(s) ran; nothing after that ran.",
    "internal": "turn ended: an internal error stopped the turn after {n} line(s) ran; nothing after that "
    "ran.",
}
_DISCARDED = {"provider": DISCARD_PROVIDER, "truncated": DISCARD_TRUNCATED, "stream": DISCARD_STREAM,
              "refused": DISCARD_REFUSED, "internal": INTERNAL}  # fmt: skip


def ended_after(kind: str, ran: int) -> str:
    """F066: the fixed line of a turn whose stream ended `kind` after `ran` submitted lines (an integer)."""
    if kind not in _ENDED_AFTER or type(ran) is not int or ran < 0:
        raise ValueError("ended_after takes a failure kind and a non-negative int")
    return _DISCARDED[kind] if ran == 0 else _ENDED_AFTER[kind].format(n=ran)


def turn_end_record(agent: str, turn: str, kind: str, ran: int) -> str:
    """F066 (security L1): the JSON record of a stream end after lines ran, or a refusal: ids, the closed kind
    and the count, never provider text."""
    if kind not in _ENDED_AFTER or type(ran) is not int or ran < 0:
        raise ValueError("turn_end_record takes a failure kind and a non-negative int")
    record = {"event": "turn_end", "agent": agent, "turn": turn, "end": kind, "ran": ran}
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


STOPPED = "hc: stopped: nothing more was planned or posted."
OVER_BUDGET = "note: the screen is larger than the prompt budget; the planner sees part of it."
# F179 (c): after a wait (a confirm card, a heads-up, an ask) the app changed or couldn't be re-checked.
FOCUS_MOVED_WHY = "the app changed while waiting"
RECHECK_WHY = "couldn't re-check the app after waiting"
FOCUS_MOVED = "the app changed while waiting for you; nothing was done. Re-planning from a fresh look."
RECHECK_FAILED = "couldn't re-check the app after waiting; nothing was done."
# F050/F051 (ADR 0038): the fresh observe right before every act step in armed Live.
STEP_RECHECK_WHY = "couldn't look at the app again right before this step"
STEP_RECHECK_FAILED = "couldn't look at the app again right before the step; nothing was done."
STALE_WHY = "the target changed on screen"
UNREACHABLE_WHY = "the app isn't reachable right now"
TRANSIENT_AGAIN = "the app moved right before the step, maybe by you; stopped so I don't get in your way."
FOCUS_MOVED_END = "the app changed while waiting for you; nothing was done."
MAX_STALE_REPLANS = 2  # F050: re-plans after a `stale` step, per run (F067 generalises the retry policy)
REPLAN_CAP = (
    f"the screen kept changing; stopped after {MAX_STALE_REPLANS} fresh looks. Nothing more was done."
)


def step_why(rule: str, *, waited: bool) -> str:
    """The fixed reason on a step refusal's denied line (never app text)."""
    if rule == UNREACHABLE:
        return UNREACHABLE_WHY
    if rule == STALE_TARGET:
        return STALE_WHY
    if rule == FOCUS_MOVED_RULE:
        return FOCUS_MOVED_WHY
    return RECHECK_WHY if waited else STEP_RECHECK_WHY


def replanning(step: int, attempt: int) -> str:
    return f"the screen changed before step {step}; looking again ({attempt} of {MAX_STALE_REPLANS})."


# F067 (docs/sprints/F067.md § 1): a failed, declined or outdated step re-plans, at most twice per step.
MAX_STEP_RETRIES = 2
PLAN_STALE_WHY = "the screen changed since the plan"
_RETRYING = {
    "failed": "step {n} didn't work; looking again ({k} of {cap}).",
    "declined": "step {n} was not approved; planning the rest again ({k} of {cap}).",
    "changed": "the screen changed before step {n}; planning the rest again ({k} of {cap}).",
    "not_opened": "step {n}'s app didn't open; planning the rest again ({k} of {cap}).",  # F193 D5
    "switching": "",  # F193 D4a: never re-planned; only the paused record's closed why
}


def _counts(*values: object) -> None:
    if any(type(v) is not int or v < 1 for v in values):
        raise ValueError("F067 lines take positive integers")


def retrying(why: str, step: int, attempt: int) -> str:
    """F067: the fixed line before a re-plan (`why` is the closed replan.Why value)."""
    _counts(step, attempt)
    return _RETRYING[why].format(n=step, k=attempt, cap=MAX_STEP_RETRIES)


def paused(step: int, tries: int, why: str = "failed") -> str:
    """F067: the step still failed after its retries, or (security review) a card was not approved; the task
    stops here (F068 adds answer and resume)."""
    _counts(step, tries)
    if why == "declined":
        return f"step {step} was not approved; paused. Tell me how to go on."
    return f"step {step} still didn't work after {tries} tries; paused. Tell me how to go on."


def paused_record(agent: str, step: int, tries: int, why: str) -> str:
    _counts(step, tries)
    if why not in _RETRYING:
        raise ValueError("paused_record takes a closed why")
    record = {"event": "paused", "agent": agent, "step": step, "tries": tries, "why": why}
    return json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def client_unreachable(app: str) -> str:
    """F051: the client's own pre-act check said unreachable (it sends no code)."""
    return f"hc: {safe_text(app, 80)} stopped being reachable just before the step ran; nothing was done."


# F183: a Live confirm card ended without a Yes (never a stop). Keyed by CancelReason value; no app text.
DECLINED_WHY = {
    "declined": "you said no",
    "timeout": "no answer in 30 s",
    "other_input": "the answer wasn't y",
    "other": "couldn't confirm safely",
}


def declined(tag: str, reason: str, *, replan: bool = False) -> str:
    """`replan` (F067): the run plans the rest again, so only the rest of this turn was dropped."""
    why = DECLINED_WHY.get(reason, DECLINED_WHY["other"])
    dropped = "turn" if replan else "task"
    return f"{tag} declined: {why}; nothing was done and the rest of this {dropped} was dropped."


def language_unknown(app: str) -> str:
    """F179 R11: the first observation had no usable app language, so presses and typing always ask."""
    return f"note: language of {safe_text(app, 40)} unknown: every press and typed text will ask first."


def who(agent: str, app: str) -> str:
    """`[agent · app]`: on every line `hc run` prints about an agent's work (spec B-18)."""
    return f"[{safe_text(agent, 40)} · {safe_text(app, 40)}]"


def header(agent: str, app: str, private: bool = False) -> str:
    """The run header; Private mode (F042) says so and names the one app."""
    only = f"Private: only {safe_text(app, 40)} · " if private else ""
    return f"hc run · Rehearsal: nothing is posted · {only}{who(agent, app)}"


def labels_line(labels: object) -> str:
    """F188 D6: Sends and Spends as the gate holds them, fixed text only. Only an exact True in labels that
    name an agent reads "on (asks once)" (S-4: each asks once); anything else reads "off"."""

    def on(name: str) -> bool:
        return type(labels) is Labels and labels.agent is not None and getattr(labels, name) is True

    sends, spends = (ON if on(n) else OFF for n in ("sends", "spends"))
    return f"Sends: {sends} · Spends: {spends}"


def task_too_long(limit: int) -> str:
    return TASK_TOO_LONG.format(limit=limit)


def disclosure(labels: str, model_hosts: tuple[str, ...], decisions_host: str | None = None,
               speech_host: str | None = None) -> str | None:  # fmt: skip
    """S-14 / US-15: which models do which job and what each cloud host receives. Hosts and labels only.
    The model sentence names planner/decisions hosts only (F095 rev 2). `decisions_host` (F092, ADR 0018): the
    decisions job's host when it isn't local (or is a custom host); it is one of `model_hosts`. The speech
    sentence (F095) names the `[stt]` host when speech would leave this Mac. None when nothing applies: no
    line, never an empty "Sent to"."""
    parts = []
    if model_hosts:
        shown = ", ".join(safe_text(h, 255) for h in model_hosts)
        parts.append(f"Sent to {shown}: your task text and the app's element text (labels and values; "
                     "no screenshots).")  # fmt: skip
    if decisions_host:
        parts.append(f"Decision checks send {safe_text(decisions_host, 255)}, for each action: the app, "
                     "the target's label (and nearby text when the control has none), and what the action "
                     "does: up to 120 characters of typed text, a key combo, a menu item, a scroll direction "
                     "or an app to launch (also in Rehearsal).")  # fmt: skip
    if speech_host:
        parts.append(f"Your recorded speech is sent to {safe_text(speech_host, 255)} for transcription.")
    if not parts:
        return None
    return f"models: {safe_text(labels, 300)}. " + " ".join(parts)


def parse_error(tag: str, line_no: int, message: str, excerpt: str) -> str:
    return f'{tag} parse error, line {line_no}: {safe_text(message, 120)}  "{safe_text(excerpt, 80)}"'


def skipped_lines(tag: str, count: int) -> str:
    """fix-planner-prose: the turn's count of quietly dropped prose/markup lines; never their text."""
    return f"{tag} skipped {int(count)} non-action lines"


def observed(tag: str, rows: int, shown: int) -> str:
    return f"{tag} observed {rows} elements; the planner sees {shown}."


def timing(tag: str, observe_ms: float, prompt_ms: float, model_ms: float, brought: int = 0) -> str:
    """F053: `· brought forward: N` only when this task brought an app forward (benchmark step 4)."""
    tail = f" · brought forward: {brought}" if brought > 0 else ""
    return (f"{tag} timing: observe {observe_ms:.1f} ms · prompt {prompt_ms:.1f} ms · "
            f"planner {model_ms:.1f} ms{tail}")  # fmt: skip


# --- F053 bring-forward (ADR 0037): fixed lines; the app name is the brain's own, escaped -------------------
BF_OK = "brought {app} forward; it stays in front until this task is done"
BF_DECLINED = "not brought forward (you said no): {app} isn't showing, so nothing was done"
BF_USER_SWITCHED = "you switched apps, so {app} wasn't brought forward again"
BF_TIMEOUT = "{app} didn't come forward in time"
# reach-any (ADR 0070): the app had no window on this screen and none came, even after it was asked to reopen.
BF_NO_WINDOW = "{app} didn't open a window"
BF_REFUSED = "couldn't bring {app} forward ({reason})"
# fix-f053-activation C0: the request was accepted but macOS never brought the app forward (cooperative
# activation, macOS 14+): say what helps instead of "(unknown)".
BF_NOT_ACTIVATED = "macOS didn't bring {app} forward; click {app} once, then run again"
BF_NO_ANSWER = "no answer from the app helper; {app} may have come forward"
BF_STOPPED = "stopped; {app} may have come forward for a moment"
BF_BACK_OK = "your app is back in front"
BF_NOT_BACK = "{app} isn't in front any more and couldn't be brought back; nothing was done"
BF_BACK_NO_ANSWER = "no answer from the app helper; {app} may still be in front"
BF_LEFT = {
    "user_moved": "left you where you are (you switched apps)",
    "secure_input": "left you where you are (secure input is on)",
    "home_gone": "left you where you are (your app quit)",
    "unknown_front": "left you where you are (couldn't tell which app is in front)",
}


def bf_line(template: str, app: str, reason: str | None = None) -> str:
    return template.format(app=safe_text(app, 40), reason=safe_text(reason or "unknown", 40))


def bf_back_no_answer(app: str) -> str:
    return bf_line(BF_BACK_NO_ANSWER, app)


def bf_back_line(app: str, status: str | None, reason: str | None) -> str | None:
    """The turn end's line: home back, left alone (with why), nothing for `none`, or no answer."""
    if status == "restored":
        return BF_BACK_OK
    if status == "left_alone":
        return BF_LEFT.get(reason or "", BF_LEFT["unknown_front"])
    return None if status == "none" else bf_back_no_answer(app)


def vision_refused(err: BaseException) -> Outcome:
    """F089: a refused vision job (`hc.providers.vision.VisionRefused`, a fixed message) is exit 16."""
    return Outcome(EXIT_VISION, stderr=f"hc: {err}")


# --- F192 D9: a launch ends the task (one fixed line; names only from the catalog or escaped) -------------
LAUNCH_NAME_MAX = 40
QUESTION_MAX = 5
LAUNCH_NEVER = "can't open that app: it is never allowed"
LAUNCH_PRIVATE = "can't open that app: Private mode works in one app only"
LAUNCH_CLAIM = "can't open that app: another agent is using it"


def launch_dropped(tag: str, count: int) -> str:
    _counts(count)
    return f"{tag} {count} line(s) after the launch were not run"


def launch_lookalike(tag: str, name: str) -> str:
    return f'{tag} "{safe_text(name, LAUNCH_NAME_MAX)}" looks like another app\'s name, so nothing was opened'


def launch_unknown(tag: str, name: str) -> str:
    return f'{tag} No app called "{safe_text(name, LAUNCH_NAME_MAX)}" is installed'


def opened(tag: str, app: str) -> str:
    """`app` is hc.core.catalog.shown(...) of the resolved entry (escaped there)."""
    return f"{tag} opened {app}"


def which_app(tag: str, candidates: tuple[str, ...], *, truncated: bool = False) -> str:
    """The ambiguity question (Rev 1 R2/R3), from catalog entries already shown by hc.core.catalog.shown and
    sorted by the resolver; at most QUESTION_MAX, then `and N more`. Never from model text."""
    listed = ", ".join(candidates[:QUESTION_MAX])
    more = len(candidates) - QUESTION_MAX
    if more > 0:
        listed += f", and {more} more"
    tail = ", or an app that isn't listed (say its bundle id)?" if truncated else "?"
    return f"{tag} Which app did you mean: {listed}{tail}"
