"""String checks for profile fields (F108): exact type, length in code points, character classes.

Refused character categories: Cc, Cf, Cs, Co, Cn, Zl, Zp (controls, bidi and zero-width format characters,
surrogates, private use, unassigned, line/paragraph separators). Multi-line fields also allow `\\n` and
`\\t`; every field allows U+200D (ZWJ) for emoji sequences. Secrets are checked once the
whole profile has parsed (`agents.secrets`). Errors come back as values, so the caller raises them outside
any `except` block.
"""

import re
import unicodedata

from hc.agents import errors as e

_BAD = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
ZWJ = "\u200d"
_ASCII_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_ASCII_CONTROL_MULTI = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")  # \t (0x09) and \n (0x0a) allowed


def bad_chars(value: str, *, multiline: bool) -> bool:
    if value.isascii():  # the only refused ASCII characters are controls (Cc)
        return bool((_ASCII_CONTROL_MULTI if multiline else _ASCII_CONTROL).search(value))
    for c in value:
        if c == ZWJ or (multiline and c in "\n\t"):
            continue
        if unicodedata.category(c) in _BAD:
            return True
    return False


def check_text(value: object, path: str, *, max_len: int, multiline: bool) -> e.ProfileError | None:
    """A free-text field: str, at most `max_len` code points, allowed characters."""
    if type(value) is not str:
        return e.fail(path, e.TYPE)
    if len(value) > max_len:
        return e.fail(path, e.TOO_LONG)
    if bad_chars(value, multiline=multiline):
        return e.fail(path, e.CHARS)
    return None


def check_name(value: object, path: str, *, max_len: int) -> e.ProfileError | None:
    """One line, 1..max_len code points, NFC, no outer whitespace, allowed characters."""
    if type(value) is not str:
        return e.fail(path, e.TYPE)
    if not value:
        return e.fail(path, e.EMPTY)
    if len(value) > max_len:
        return e.fail(path, e.TOO_LONG)
    if (
        bad_chars(value, multiline=False)
        or value != value.strip()
        or unicodedata.normalize("NFC", value) != value
    ):
        return e.fail(path, e.CHARS)
    return None
