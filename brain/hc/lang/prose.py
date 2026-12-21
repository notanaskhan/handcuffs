"""Prose and markup lines in a planner answer (fix-planner-prose, 2026-12-21).

A model sometimes writes sentences or fake tool-call markup between its action lines. Such a line fails to
parse and never runs either way; `is_prose` tells it apart from a malformed action line so the turn loop can
drop it quietly (a `skipped` parse span) instead of printing a parse error for it.

Asked only about a line that already failed to parse. The text is NFKC-normalised, format characters (ZWSP,
BOM, ...) are removed and Unicode whitespace is stripped. The line is action-shaped (it stays a visible parse
error) when any of these holds:
- a token is an element ref (`e8`; a Cyrillic look-alike U+0435 counts too);
- it contains a double-quoted string (`"..."` or curly quotes);
- it starts with a lowercase Latin word (`tapp e8`, `bring_forward`);
- its first word, after bullets, numbering, backticks and `>` are stripped and casefolded, is a planner verb,
  a common action word (click, press, type, ...) or near a planner verb (edit distance 2; 1 when either word
  has at most 3 letters, so "The ..." and "So ..." stay prose).
Anything else (a sentence, `<invoke>`, a fence, a rule line) is prose. Never raises.
"""

import re
import unicodedata

from hc.lang.parser import VERB_WORDS

ACTION_WORDS = frozenset(
    {"click", "press", "type", "enter", "select", "choose", "open", "scroll", "swipe", "drag", "hover"}
    | {"write", "fill", "submit", "go"}
)
_REF = re.compile(r"(?<!\w)[e\u0435]\d+(?!\w)")
_QUOTED = re.compile(r'"[^"]*"|“[^”]*”')
_LOWER_START = re.compile(r"[A-Za-z_]+")
_LEAD = re.compile(r"(?:[-*+•·>`]+|\d+[.)])\s*")
_WORD = re.compile(r"[^\W\d]+")
_BLANK = " \t"


def is_prose(text: str) -> bool:
    if not isinstance(text, str):
        return False
    raw = text.strip(_BLANK)
    if not raw or raw.startswith("#"):  # blank or a comment: the parser's None, never prose
        return False
    line = _clean(text)
    if _REF.search(line) or _QUOTED.search(line):
        return False
    start = _LOWER_START.match(line)
    if start is not None and start.group(0).islower():
        return False
    word = _first_word(line)
    return word is None or not _verb_like(word)


def _clean(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in folded if unicodedata.category(ch) != "Cf").strip()


def _first_word(line: str) -> str | None:
    rest = line
    while True:
        lead = _LEAD.match(rest)
        if lead is None or lead.end() == 0:
            break
        rest = rest[lead.end() :]
    match = _WORD.search(rest)
    return match.group(0).casefold() if match else None


def _verb_like(word: str) -> bool:
    if word in VERB_WORDS or word in ACTION_WORDS:
        return True
    for verb in VERB_WORDS:
        limit = 1 if min(len(word), len(verb)) <= 3 else 2
        if abs(len(word) - len(verb)) <= limit and _distance(word, verb) <= limit:
            return True
    return False


def _distance(a: str, b: str) -> int:
    """Optimal string alignment distance (a swap of two neighbours counts as one edit)."""
    rows = [list(range(len(b) + 1))]
    for i, ca in enumerate(a, 1):
        row = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            row[j] = min(rows[-1][j] + 1, row[j - 1] + 1, rows[-1][j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                row[j] = min(row[j], rows[-2][j - 2] + 1)
        rows.append(row)
    return rows[-1][-1]
