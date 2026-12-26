"""Labels that name an effect the user must own (the gate's own word lists): a send, a payment, a spend or a
delete; and (v1.29, security review MEDIUM) quitting, closing or signing out, which a menu shortcut could do
unseen."""

from typing import Final

from hc.safety.label_words import SPEND_PHRASES, SPEND_WORDS, fold, tokens
from hc.safety.pay_words import pay_word
from hc.safety.send_words import send_word

DELETE_WORDS: Final = frozenset({"delete", "remove", "erase", "discard", "trash", "unsubscribe"})
LEAVE_WORDS: Final = frozenset({"quit", "close", "logout", "restart", "shutdown", "empty", "clear", "revert"})
LEAVE_PHRASES: Final = ("log out", "sign out", "shut down", "force quit")


def effectful_label(label: str | None) -> bool:
    """A label that names a send, a payment, a spend or a delete."""
    if not label:
        return False
    words = tokens(fold(label))
    joined = " ".join(words)
    spends = any(w in SPEND_WORDS or w in DELETE_WORDS for w in words)
    spends = spends or any(p in joined for p in SPEND_PHRASES)
    return send_word([label]) or pay_word([label]) or spends


def leaves_label(label: str | None) -> bool:
    """`effectful_label`, or a quit / close / sign out."""
    if not label:
        return False
    words = tokens(fold(label))
    joined = " ".join(words)
    leaves = any(w in LEAVE_WORDS for w in words) or any(p in joined for p in LEAVE_PHRASES)
    return leaves or effectful_label(label)
