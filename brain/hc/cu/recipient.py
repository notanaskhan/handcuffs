"""ADR 0081 security pass H1: a recipient typed into a recipient field must be one the user named.

`mismatch(focus, text, names)` is True when the focus is a text field whose own label or nearby label reads
as a recipient field (To, Cc, Bcc, recipient, add people, invite, and their common forms) and the typed text
contains none of the names the user said (case-insensitive substring). The loop then removes every asked send
of the task (hc.session.heard.taint): the next send keeps its card. It only ever removes permission, so a
label read wrongly costs a card, never a silent send. No app or site is named.
"""

import re
from typing import Any, Final

from hc.core.match import normalise
from hc.safety.intent import TargetInfo

ROLES: Final = frozenset({"AXTextField", "AXComboBox", "AXTextArea", "AXSearchField", "AXTokenField"})
WORDS: Final = frozenset({"to", "cc", "bcc", "recipient", "recipients", "invite", "invitees", "guests",
                          "para", "destinatario", "destinatarios", "destinataire", "destinataires", "a", "an",
                          "empfanger", "aan", "ontvanger", "destinatari", "cco", "cci"})  # fmt: skip
PHRASES: Final = ("add people", "add recipients", "add guests", "send to", "share with", "people")
LABEL_MAX: Final = 60
_WORD = re.compile(r"[\w'-]+")


def recipient_field(focus: TargetInfo | None) -> bool:
    if focus is None or focus.role not in ROLES or focus.secure:
        return False
    for text in (focus.label, focus.near):
        if not isinstance(text, str) or not text.strip() or len(text) > LABEL_MAX:
            continue
        tokens = _WORD.findall(normalise(text))
        joined = " ".join(tokens)
        if (len(tokens) <= 3 and not WORDS.isdisjoint(tokens)) or any(p in joined for p in PHRASES):
            return True
    return False


def mismatch(focus: TargetInfo | None, text: str | None, names: tuple[str, ...]) -> bool:
    if not recipient_field(focus):
        return False
    typed = normalise(text or "")
    return not any(normalise(n) in typed for n in names if n.strip())


_TOKEN = re.compile(r"[\w'@+.-]+")  # an address stays one token ("sam.evil@x.example" is not "sam")


def _tokens(text: str) -> list[str]:
    return [t.strip(".-'") for t in _TOKEN.findall(text.casefold()) if t.strip(".-'")]


def _name_in(name: str, evidence: str) -> bool:
    """Every word of the name, in order, as whole tokens of the evidence ("Sam" in "Sam Lee | Chat", never in
    "Samantha" or "sam.evil@x")."""
    want = _tokens(name)
    have = _tokens(evidence)
    if not want or len(want) > len(have):
        return False
    return any(have[i : i + len(want)] == want for i in range(len(have) - len(want) + 1))


def verified(context: Any, facts: Any, names: tuple[str, ...], here: bool, start_title: str | None) -> bool:
    """Re-check HIGH 2: an asked send may go without a card only when the screen shows it lands where the user
    said: a name they said appears as whole words in the front window's title, the focused element or the
    element being pressed (its label, nearby label or value), or one of the window's labelled controls; or,
    for "reply / here", the front window is still the conversation that was open when the task started.
    Anything unreadable is unverified (the card returns). Fresh facts only (taken after the countdown)."""
    texts: list[str] = []
    title = getattr(context, "window_title", None) if context is not None else None
    if isinstance(title, str):
        texts.append(title)
    focused = getattr(context, "focused", None) if context is not None else None
    for source in (focused, facts):
        for attr in ("label", "near", "value"):
            value = getattr(source, attr, None) if source is not None else None
            if isinstance(value, str):
                texts.append(value)
    for control in (getattr(context, "controls", None) or [])[:25] if context is not None else []:
        label = getattr(control, "label", None)
        if isinstance(label, str):
            texts.append(label)
    if any(_name_in(n, t) for n in names if n.strip() for t in texts):
        return True
    return bool(here and isinstance(title, str) and title.strip() and title == start_title)


__all__ = ["mismatch", "recipient_field", "verified"]
