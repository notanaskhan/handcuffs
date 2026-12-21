"""Prose and markup lines in a planner answer (fix-planner-prose, 2026-12-21).

A model sometimes writes sentences or fake tool-call markup between its action lines. Such a line fails to
parse and never runs either way; `is_prose` tells it apart from a malformed action line so the turn loop can
drop it quietly (a `skipped` parse span) instead of printing a parse error for it.

Asked only about a line that already failed to parse. A line is prose when its first Latin-letter word is not
a planner verb (in any case) and either something comes before that word (markup, a bullet, a fence) or the
word is not all lowercase (a sentence). A line with no Latin word at all is prose. Anything else looks like an
action attempt ("tapp e8", "click e8", "Tap e8 e9", "- tap e8") and stays a parse error. Never raises.
"""

import re

from hc.lang.parser import VERB_WORDS

_WORD = re.compile(r"[A-Za-z_]+")
_BLANK = " \t"


def is_prose(text: str) -> bool:
    if not isinstance(text, str):
        return False
    line = text.strip(_BLANK)
    if not line or line.startswith("#"):  # blank or a comment: the parser's None, never prose
        return False
    match = _WORD.search(line)
    if match is None:
        return True
    word = match.group(0)
    if word.lower() in VERB_WORDS:
        return False
    return match.start() > 0 or not word.islower()
