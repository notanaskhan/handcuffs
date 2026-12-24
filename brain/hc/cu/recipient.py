"""ADR 0081 security pass H1: a recipient typed into a recipient field must be one the user named.

`mismatch(focus, text, names)` is True when the focus is a text field whose own label or nearby label reads
as a recipient field (To, Cc, Bcc, recipient, add people, invite, and their common forms) and the typed text
contains none of the names the user said (case-insensitive substring). The loop then removes every asked send
of the task (hc.session.heard.taint): the next send keeps its card. It only ever removes permission, so a
label read wrongly costs a card, never a silent send. No app or site is named.
"""

import re
from typing import Final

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


__all__ = ["mismatch", "recipient_field"]
