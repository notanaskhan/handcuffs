"""Offline heuristics for the three non-gate checks (F092, ADR 0018): pure, no I/O, no model.

Each returns a sure answer or None (unsure). DecisionChecks asks the model only when the heuristic is
unsure, so a sure heuristic is the boundary screen text can't talk past.
- addressed: push-to-talk held -> yes; the utterance's first words are this agent's name -> yes; another
  agent's name -> no; both, or neither -> unsure. Words are compared NFKC + casefold + confusable-folded
  (core.fold.skeleton), whole words only: "Novak" is not "Nova".
- step done: verify verified -> done; failed or refused -> not_done; a non-secure put whose after-readback
  value is exactly the typed text -> done; otherwise unsure.
- plan stale: any remaining ref gone or moved, or the title changed -> stale; the same table generation
  with nothing missing or moved -> fresh; otherwise unsure.
"""

import re
import unicodedata

from hc.core.fold import skeleton
from hc.decide.addressed import AddressedQuestion
from hc.decide.answers import AddressedAnswer, StaleAnswer, StepAnswer
from hc.decide.from_action import StaleQuestion, StepQuestion, Verify

_WORD = re.compile(r"\w+")


def _words(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return [w for w in (skeleton(m) for m in _WORD.findall(folded)) if w]


def _leads(utterance: list[str], name: str) -> bool:
    words = _words(name)
    return bool(words) and utterance[: len(words)] == words


def addressed_guess(q: AddressedQuestion) -> AddressedAnswer | None:
    if q.push_to_talk:
        return AddressedAnswer.YES
    words = _words(q.utterance)
    mine = _leads(words, q.agent_name)
    other = any(_leads(words, n) for n in q.other_names if _words(n) != _words(q.agent_name))
    if mine and not other:
        return AddressedAnswer.YES
    if other and not mine:
        return AddressedAnswer.NO
    return None


def step_guess(q: StepQuestion) -> StepAnswer | None:
    if q.verify is Verify.VERIFIED:
        return StepAnswer.DONE
    if q.verify in (Verify.FAILED, Verify.REFUSED):
        return StepAnswer.NOT_DONE
    if q.expected and not q.facts.secure and q.after.value == q.expected:
        return StepAnswer.DONE
    return None


def stale_guess(q: StaleQuestion) -> StaleAnswer | None:
    change = q.change
    if change.refs_missing or change.refs_moved or change.title_changed:
        return StaleAnswer.STALE
    if change.same_gen:
        return StaleAnswer.FRESH
    return None
