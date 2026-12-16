"""Untrusted-data fencing for the planner prompt (spec S-10, plan.md 4.1).

Everything from the screen, a transcript, a file, a profile or a note goes between two marker lines that
the data itself can never contain or imitate:
  - a line that reads like a marker in match form (spoofed letters, hidden characters, odd spacing, any
    brackets) has that phrase replaced by `[fence-like text removed]` (checked on the raw line);
  - invisible characters (the F013 categories, except newline) are escaped, so nothing hides beside a marker;
  - runs of 2+ angle-bracket-like characters become ‹/›, so `<<<`/`>>>` can't appear.
Deterministic, so prompts stay cacheable.
"""

import re
import unicodedata
from typing import Literal

from hc.core.match import normalise
from hc.observe.table import ESCAPED_CATEGORIES

Kind = Literal["screen", "transcript", "file", "profile", "note"]
KINDS: frozenset[str] = frozenset({"screen", "transcript", "file", "profile", "note"})
_OPEN = frozenset("<＜﹤‹〈⟨")
_BRACKET_RUN = re.compile("[<>＜＞﹤﹥‹›〈〉⟨⟩]{2,}")
_FAKE_MARKER = re.compile(r"untrusted\W*(?:[a-z]+\W*)?data\W*(?:begin|end)")
REMOVED = "[fence-like text removed]"


def markers(kind: str) -> tuple[str, str]:
    name = kind.upper()
    return f"<<<UNTRUSTED {name} DATA BEGIN>>>", f"<<<UNTRUSTED {name} DATA END>>>"


def _escape_invisible(text: str) -> str:
    if all(line.isprintable() for line in text.split("\n")):  # fast path: nothing invisible
        return text
    out = []
    for c in text:
        if c != "\n" and unicodedata.category(c) in ESCAPED_CATEGORIES:
            code = ord(c)
            out.append(f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}")
        else:
            out.append(c)
    return "".join(out)


def _flatten_brackets(text: str) -> str:
    return _BRACKET_RUN.sub(lambda m: "".join("‹" if c in _OPEN else "›" for c in m.group()), text)


_ASCII_HINT = re.compile(r"untrusted", re.IGNORECASE)


def _defuse_line(line: str) -> str:
    if line.isascii() and not _ASCII_HINT.search(line):  # fast path: plain ASCII without the word
        return line
    folded = normalise(line)
    if not _FAKE_MARKER.search(folded):
        return line
    return _FAKE_MARKER.sub(REMOVED, folded)


def fence(kind: Kind, text: str) -> str:
    if kind not in KINDS:
        raise ValueError(f"unknown fence kind; expected one of {sorted(KINDS)}")
    if not isinstance(text, str):
        raise TypeError("fence() takes text")
    body = text[:-1] if text.endswith("\n") else text
    body = "\n".join(_defuse_line(line) for line in body.split("\n"))  # on raw text: before escaping
    body = _flatten_brackets(_escape_invisible(body))
    begin, end = markers(kind)
    return f"{begin}\n{body}\n{end}\n" if body else f"{begin}\n{end}\n"
