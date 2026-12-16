"""Untrusted-data fencing for the planner prompt (spec S-10, plan.md 4.1).

Everything from the screen, a transcript, a file, a profile or a note goes between two marker lines that
carry a per-session random tag (`new_tag()`), so data can't know, let alone reproduce, the real END marker.
Inside the block:
  - any line that, in match form with all spacing and punctuation removed, contains "untrusted" or the
    session tag is replaced by `[fence-like text removed]` (covers spoofed letters, hidden characters,
    underscores, extra words, reversed order, letter-spaced text);
  - invisible characters (the F013 categories, except newline) are escaped as \\uXXXX / \\U000XXXXX;
  - runs of 2+ angle-bracket-like characters become ‹/›, so `<<<`/`>>>` can't appear.
Deterministic for a given tag, so prompts stay cacheable within a session.
"""

import re
import secrets
import unicodedata
from functools import cache
from typing import Literal

from hc.core.match import lookalikes, normalise
from hc.observe.table import ESCAPED_CATEGORIES

Kind = Literal["screen", "transcript", "file", "profile", "note"]
KINDS: frozenset[str] = frozenset({"screen", "transcript", "file", "profile", "note"})
REMOVED = "[fence-like text removed]"
_TAG = re.compile(r"[0-9a-f]{8,32}")
_OPEN = frozenset("<＜﹤‹〈⟨˂❮≪«⦉ᐸ")
_CLOSE = frozenset(">＞﹥›〉⟩˃❯≫»⦊ᐳ")
_BRACKET_RUN = re.compile("[" + re.escape("".join(sorted(_OPEN | _CLOSE))) + "]{2,}")
_NOT_ALNUM = re.compile(r"[^a-z0-9]+")
_WORD = "untrusted"
# Code point ranges scanned once for characters that fold to Latin letters or digits.
_RANGES = ((0x80, 0x3000), (0xA640, 0xA800), (0xFF00, 0xFFF0), (0x1D400, 0x1D800), (0x1F100, 0x1F200))


def new_tag() -> str:
    """A fresh per-session marker tag (12 hex characters)."""
    return secrets.token_hex(6)


def markers(kind: str, tag: str) -> tuple[str, str]:
    name = kind.upper()
    return f"<<<UNTRUSTED {name} DATA BEGIN {tag}>>>", f"<<<UNTRUSTED {name} DATA END {tag}>>>"


# Letter counts of the word, rarest letters first so most lines fail the check after one pass.
_NEEDED = tuple(sorted(((c, _WORD.count(c)) for c in set(_WORD)), key=lambda lc: "udnrste".index(lc[0])))


@cache
def _letter_classes() -> dict[str, re.Pattern[str]]:
    """For each letter of "untrusted": a class of every character that folds to it."""
    found: dict[str, set[str]] = {t: {t, t.upper()} for t in _WORD}
    for k, v in lookalikes().items():
        if v.lower() in found:
            found[v.lower()].add(k)
    for start, end in _RANGES:
        for c in map(chr, range(start, end)):
            folded = normalise(c)
            if folded in found:
                found[folded].add(c)
    return {t: re.compile("[" + re.escape("".join(sorted(cs))) + "]") for t, cs in found.items()}


def _could_spell_word(line: str) -> bool:
    """Cheap upper bound: enough characters that fold to each letter of "untrusted" (rarest checked first)."""
    classes = _letter_classes()
    return all(len(classes[letter].findall(line)) >= count for letter, count in _NEEDED)


def _mentions(line: str, tag: str) -> bool:
    if line.isascii():  # fast path: ASCII has no look-alikes; match form is lowercase without punctuation
        collapsed = _NOT_ALNUM.sub("", line.lower())
        return _WORD in collapsed or tag in collapsed
    # The tag is random and secret, so compatibility folding is enough for it; look-alikes don't matter.
    if tag in _NOT_ALNUM.sub("", unicodedata.normalize("NFKC", line).lower()):
        return True
    return _could_spell_word(line) and _WORD in _NOT_ALNUM.sub("", normalise(line))


def _escape_invisible(line: str) -> str:
    if line.isprintable():
        return line
    out = []
    for c in line:
        if unicodedata.category(c) in ESCAPED_CATEGORIES:
            code = ord(c)
            out.append(f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}")
        else:
            out.append(c)
    return "".join(out)


def _flatten_brackets(text: str) -> str:
    return _BRACKET_RUN.sub(lambda m: "".join("‹" if c in _OPEN else "›" for c in m.group()), text)


def fence(kind: Kind, text: str, *, tag: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown fence kind; expected one of {sorted(KINDS)}")
    if not isinstance(text, str):
        raise TypeError("fence() takes text")
    if not isinstance(tag, str) or not _TAG.fullmatch(tag):
        raise ValueError("tag must be 8-32 lowercase hex characters (use new_tag())")
    body = text[:-1] if text.endswith("\n") else text
    lines = [REMOVED if _mentions(line, tag) else line for line in body.split("\n")]
    body = _flatten_brackets("\n".join(_escape_invisible(line) for line in lines))
    begin, end = markers(kind, tag)
    return f"{begin}\n{body}\n{end}\n" if body else f"{begin}\n{end}\n"
