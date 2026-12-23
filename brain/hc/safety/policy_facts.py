"""Fact readers for the policy rows no older stage owns (docs/policy.md, hc.safety.policy_stage).

Each reader looks at our own structured facts (bundle ids, the AX element's role / context / label, the
grant check's reasons, the hit-test extras) and only ever *adds* a situation. Screen text is data: words on
screen can only flag a CAPTCHA, the payment step or a discard press (all stricter), never allow anything.

- password manager: the app (for a launch, the launched app) is under risk.toml [password_manager].
- permission prompt: hc.safety.grant found a grant or consent word on a control in a modal / consent /
  system-prompt context, or a browser security override anywhere.
- CAPTCHA: the element's words (label, value, and near text when the label doesn't name it) name a human
  check; or the hit-test extras say `captcha`.
- payment step: the element's words name a payment-card field or a wallet button; typed text holds a card
  number (13-19 digits passing the Luhn check); or the hit-test extras say `payment`.
- unsaved work: a quit or close while the hit-test extras say `unsaved` (AXDocumentEdited); or a press of
  Don't Save / Discard / Revert in a sheet or dialog.

Hit-test extras (vision path, ADR 0073): a resolver may offer `policy_facts()` returning a mapping with any of
`member` (the computer-use member, a str), `unsaved`, `captcha`, `payment` (bools). Anything else, a wrong
type or a raising call is ignored: extras only ever add a situation or raise a kind.
"""

import re
from dataclasses import dataclass
from typing import Any

from hc.core.action import Action, Verb
from hc.core.match import FIELD_CAP, has_phrase, normalise
from hc.safety import grant
from hc.safety.intent import TargetInfo, is_named, lookup

CAPTCHA_PHRASES = ("captcha", "recaptcha", "hcaptcha", "not a robot", "verify you are human",
                   "verify you re human", "verify that you are human", "are you human", "are you a robot",
                   "human verification", "prove you are human", "security challenge",
                   "turnstile")  # fmt: skip
PAYMENT_PHRASES = ("card number", "credit card", "debit card", "cardholder", "card holder", "name on card",
                   "cvv", "cvv2", "cvc", "csc", "card security code", "card verification", "expiry",
                   "expiration date", "exp date", "mm yy", "apple pay", "google pay")  # fmt: skip
DISCARD_PHRASES = ("don t save", "dont save", "do not save", "discard", "revert")
DISCARD_CONTEXTS = frozenset({"sheet", "dialog"})
OVERRIDES = frozenset(
    {
        "grant:word:unsafe",
        "grant:word:visit_this_unsafe_website",
        "grant:word:visit_this_unsafe_site",
        "grant:word:keep_anyway",
        "grant:word:open_anyway",
    }
)
_TARGETED = frozenset({Verb.TAP, Verb.PICK, Verb.PUT})
_WORDS = re.compile(r"[^a-z0-9]+")
_DIGITS = re.compile(r"(?<![0-9])(?:[0-9][ -]?){12,18}[0-9](?![0-9])")


@dataclass(frozen=True, slots=True)
class Extras:
    member: str | None = None
    unsaved: bool = False
    captcha: bool = False
    payment: bool = False


def extras(resolver: Any) -> Extras:
    """The resolver's optional hit-test extras; any error or wrong type reads as nothing."""
    try:
        read = getattr(resolver, "policy_facts", None)
        got = read() if callable(read) else None
        if not isinstance(got, dict):
            return Extras()
        member = got.get("member")
        return Extras(member if type(member) is str and len(member) <= 40 else None,
                      got.get("unsaved") is True, got.get("captcha") is True,
                      got.get("payment") is True)  # fmt: skip
    except Exception:
        return Extras()


def element(action: Action, resolver: Any) -> TargetInfo | None:
    """The element an action touches: the target for tap / pick / put, the focus for keys; None if unknown."""
    if action.verb in _TARGETED and isinstance(action.target, str):
        got, ok = lookup(resolver, "resolve", action.target)
    elif action.verb is Verb.KEYS:
        got, ok = lookup(resolver, "focused")
    else:
        return None
    return got if ok else None


def _words(target: TargetInfo, *, value: bool) -> str:
    named = is_named(target)
    parts = [target.label, None if named else target.near, target.value if value else None]
    text = " ".join(p[:FIELD_CAP] for p in parts if p)
    return " " + _WORDS.sub(" ", normalise(text)) + " "


def _any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(has_phrase(text, p) for p in phrases)


def captcha(target: TargetInfo | None) -> bool:
    return target is not None and _any(_words(target, value=True), CAPTCHA_PHRASES)


def payment(target: TargetInfo | None) -> bool:
    return target is not None and _any(_words(target, value=False), PAYMENT_PHRASES)


def _luhn(digits: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(digits)):
        d = int(c) * (2 if i % 2 else 1)
        total += d - 9 if d > 9 else d
    return total % 10 == 0


def card_number_text(action: Action) -> bool:
    """Typed text holding a card number: 13-19 digits (spaces or dashes allowed) that pass the Luhn check."""
    if action.verb is not Verb.PUT:
        return False
    text = str(action.args.get("text", ""))[:FIELD_CAP]
    return any(_luhn(re.sub(r"[ -]", "", m)) for m in _DIGITS.findall(text))


def discard(target: TargetInfo | None) -> bool:
    """A Don't Save / Discard / Revert control in a sheet or dialog: pressing it loses unsaved work."""
    if target is None or target.context not in DISCARD_CONTEXTS:
        return False
    return _any(" " + _WORDS.sub(" ", normalise((target.label or "")[:FIELD_CAP])) + " ", DISCARD_PHRASES)


def permission(granted: tuple[str, ...]) -> bool:
    """A grant reading that is a permission prompt: a grant / context word in a modal, consent or system
    prompt context, or a browser security override anywhere."""
    if not OVERRIDES.isdisjoint(granted):
        return True
    word = any(r.startswith("grant:word:") for r in granted)
    return word and any(r.startswith("grant:context:") for r in granted)


def grant_reasons(action: Action, resolver: Any) -> tuple[str, ...]:
    return grant.check(action, resolver)


__all__ = [
    "CAPTCHA_PHRASES",
    "DISCARD_PHRASES",
    "OVERRIDES",
    "PAYMENT_PHRASES",
    "Extras",
    "captcha",
    "card_number_text",
    "discard",
    "element",
    "extras",
    "grant_reasons",
    "payment",
    "permission",
]
