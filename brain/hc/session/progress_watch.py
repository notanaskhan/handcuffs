"""Loop and no-progress detection, and the planner's memory of its own steps (web-act; any app).

Live case 2026-12-22: "open chrome and open a new tab open youtube and search for lo fi music" ran 37+ steps
of "press keys", "wait", "look": each new turn got only an integers-only note, so the planner, seeing the
TRANSCRIPT again, opened yet another new tab (the human's Chrome had 12 fresh "New tab" tabs). Two fixes:

- `Trail.note()`: the steps already run in this task, oldest first, in a closed vocabulary only: the verb,
  a keys combo when every key in it is a known key name (hc.safety.intent.normalise_combo), the target's role
  as the table names it (ROLE_ALIASES, else "element"), whether it is on a page (`in_web`), and how it went
  (done / sent / may not have worked / not done). Never a label, value, ref, title, typed text or model text.
- `Trail.end_turn()`: a turn makes progress when a step of it was verified and its step pattern differs from
  the two turns before; `wait` and `look` count in the pattern, so a wait + look cycle is no progress.
  NO_PROGRESS_TURNS turns in a row without progress stop the task with one plain sentence. A turn with no
  runnable line at all (prose, markup or parse errors only) gets one fixed note to try again; the second in a
  row stops the task.
"""

from collections import deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from hc.act.dispatcher import INPUT_VERBS, Dispatched
from hc.core.action import Action, Verb
from hc.observe.table import ROLE_ALIASES
from hc.safety.intent import MODIFIERS, normalise_combo

NO_PROGRESS_TURNS = 3
HISTORY_MAX = 12
NO_PROGRESS_SAID = "I kept trying the same steps without getting anywhere, so I stopped"
NO_ACTIONS_SAID = "The model didn't reply with steps I could run, so I stopped"
NO_ACTIONS_NOTE = (
    "Your previous reply had no action line that could run. Reply with action lines only, exactly as in "
    "EXAMPLES, starting with the first action."
)
_TARGETED = frozenset({Verb.TAP, Verb.PUT, Verb.PICK, Verb.SCROLL})
_SHOWN_VERBS = INPUT_VERBS | {Verb.FIND}


class Stop(StrEnum):
    NO_PROGRESS = "no_progress"
    NO_ACTIONS = "no_actions"
    RETRY_NO_ACTIONS = "retry_no_actions"  # the first empty reply: one more turn with NO_ACTIONS_NOTE


def _combo(action: Action) -> str:
    raw = action.args.get("combo")
    keys = normalise_combo(raw) if isinstance(raw, str) and len(raw) <= 200 else None
    if keys is None:
        return "keys"
    mods = sorted(keys & MODIFIERS)
    rest = sorted(keys - MODIFIERS)
    return "keys " + "+".join([*mods, *rest])


def _target(action: Action, resolver: Any) -> str:
    info = None
    try:
        info = resolver.resolve(action.target) if action.target else None
    except Exception:
        info = None
    role = getattr(info, "role", None)
    name = ROLE_ALIASES.get(role, "element") if isinstance(role, str) else "element"
    where = " on the page" if getattr(info, "in_web", None) is True else ""
    article = "an" if name[0] in "aeiou" else "a"
    return f"{article} {name}{where}"


def _how(done: Dispatched) -> str:
    if done.event == "denied":
        return "not done"
    if done.status == "verified":
        return "done"
    if done.status is None:
        return "planned" if done.event == "planned" else "sent"
    return "not done" if done.status == "refused" else "may not have worked"


def describe(action: Action, done: Dispatched, resolver: Any) -> str:
    """One step in the closed vocabulary (module doc)."""
    verb = action.verb
    if verb is Verb.KEYS:
        what = _combo(action)
    elif verb in _TARGETED:
        what = f"{verb.value} {'into' if verb is Verb.PUT else 'on'} {_target(action, resolver)}"
    else:
        what = verb.value
    return f"{what} ({_how(done)})"


@dataclass(slots=True)
class Trail:
    history: deque[str] = field(default_factory=lambda: deque(maxlen=HISTORY_MAX))
    shown: int = 0  # steps described so far (numbering)
    turn: list[str] = field(default_factory=list)  # this turn's step pattern (verbs and keys only)
    verified: bool = False
    patterns: deque[tuple[str, ...]] = field(default_factory=lambda: deque(maxlen=2))
    quiet: int = 0
    empty: int = 0
    recent: deque[str] = field(default_factory=lambda: deque(maxlen=2))  # the last two steps' patterns

    def add(self, action: Action, done: Dispatched, resolver: Any) -> None:
        """After one submitted line (never raises)."""
        try:
            pattern = _combo(action) if action.verb is Verb.KEYS else action.verb.value
            self.turn.append(pattern)
            if action.verb in INPUT_VERBS:
                self.recent.append(pattern)
            self.verified = self.verified or done.status == "verified"
            if action.verb in _SHOWN_VERBS:
                self.shown += 1
                self.history.append(f"{self.shown}. {describe(action, done, resolver)}")
        except Exception:
            return

    def self_moved(self) -> bool:
        """The input step before the latest one was a launch or a shortcut (keys with a modifier): the
        agent's own move of the front app or the focus."""
        if len(self.recent) < 2:
            return False
        before = self.recent[0]
        return before == Verb.LAUNCH.value or (before.startswith("keys ") and "+" in before)

    def moved(self) -> None:
        """The task moved to another app: that is progress."""
        self.quiet, self.turn, self.verified = 0, [], False

    def end_turn(self, *, ran: int, noise: int) -> Stop | None:
        """After a turn that ended and plans again (`Again`)."""
        pattern, verified = tuple(self.turn), self.verified
        self.turn, self.verified = [], False
        if ran == 0 and noise > 0:
            self.empty += 1
            self.quiet += 1
            return Stop.NO_ACTIONS if self.empty >= 2 else Stop.RETRY_NO_ACTIONS
        self.empty = 0
        repeated = pattern in self.patterns
        self.patterns.append(pattern)
        if verified and not repeated:
            self.quiet = 0
            return None
        self.quiet += 1
        return Stop.NO_PROGRESS if self.quiet >= NO_PROGRESS_TURNS else None

    def note(self) -> str | None:
        if not self.history:
            return None
        steps = "; ".join(self.history)
        return (
            f"Steps you already ran in this task, oldest first: {steps}. Don't repeat a step that is done; "
            "continue from the screen below."
        )
