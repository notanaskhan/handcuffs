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
from typing import Literal

from hc.core.fold import skeleton
from hc.observe.table import ESCAPED_CATEGORIES

# ADR 0085: "integration" is what the calendar, reminders and contacts stores returned (the user's own data)
Kind = Literal["screen", "transcript", "file", "profile", "note", "integration"]
KINDS: frozenset[str] = frozenset({"screen", "transcript", "file", "profile", "note", "integration"})
REMOVED = "[fence-like text removed]"
_TAG = re.compile(r"[0-9a-f]{8,32}")
_OPEN = frozenset("<＜﹤‹〈⟨˂❮≪«⦉ᐸ〈❬❰⧼⟪≺ᐊ")
_CLOSE = frozenset(">＞﹥›〉⟩˃❯≫»⦊ᐳ〉❭❱⧽⟫≻ᐅ")
_BRACKETS = _OPEN | _CLOSE
_BRACKET_RUN = re.compile("[" + re.escape("".join(sorted(_OPEN | _CLOSE))) + "]{2,}")
# Combining marks right after a bracket are dropped, so brackets split by marks still form a run.
_WORD = "untrusted"
_ESCAPE = re.compile(r"\\(?:u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8})")  # how table and fence write hidden characters


def new_tag() -> str:
    """A fresh per-session marker tag (12 hex characters)."""
    return secrets.token_hex(6)


def check_tag(tag: object) -> str:
    """The tag if it is a valid session tag (8-32 lowercase hex), else ValueError."""
    if not isinstance(tag, str) or not _TAG.fullmatch(tag):
        raise ValueError("tag must be 8-32 lowercase hex characters (use new_tag())")
    return tag


def markers(kind: str, tag: str) -> tuple[str, str]:
    name = kind.upper()
    return f"<<<UNTRUSTED {name} DATA BEGIN {tag}>>>", f"<<<UNTRUSTED {name} DATA END {tag}>>>"


def _mentions(line: str, tag: str) -> bool:
    """Whether the line's ASCII skeleton (look-alikes folded, punctuation and spaces removed) holds the
    marker word or the session tag, read both as it is and with literal \\uXXXX / \\U000XXXXX escapes
    dropped: the element table escapes hidden characters before fencing (F047 red team)."""
    for form in (line, _ESCAPE.sub("", line)):
        collapsed = skeleton(form)
        if _WORD in collapsed or tag in collapsed:
            return True
    return False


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


def _drop_marks_after_brackets(text: str) -> str:
    out: list[str] = []
    after_bracket = False
    for c in text:
        if after_bracket and unicodedata.category(c) in ("Mn", "Me"):
            continue
        after_bracket = c in _BRACKETS
        out.append(c)
    return "".join(out)


def _flatten_brackets(text: str) -> str:
    if any(c in _BRACKETS for c in text):
        text = _drop_marks_after_brackets(text)
    return _BRACKET_RUN.sub(lambda m: "".join("‹" if c in _OPEN else "›" for c in m.group()), text)


def fence(kind: Kind, text: str, *, tag: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown fence kind; expected one of {sorted(KINDS)}")
    if not isinstance(text, str):
        raise TypeError("fence() takes text")
    check_tag(tag)
    body = text[:-1] if text.endswith("\n") else text
    lines = [REMOVED if _mentions(line, tag) else line for line in body.split("\n")]
    body = _flatten_brackets("\n".join(_escape_invisible(line) for line in lines))
    begin, end = markers(kind, tag)
    return f"{begin}\n{body}\n{end}\n" if body else f"{begin}\n{end}\n"
