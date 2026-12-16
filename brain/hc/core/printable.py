"""Printable text: make untrusted text (screen labels, model output) safe to show on one line.

Newline becomes ⏎; quotes and backslashes are escaped; control, format, surrogate, private-use, unassigned
and line/paragraph-separator characters become \\uXXXX or \\U000XXXXX. Shared by the element table
(observe) and the dispatcher's printed events (act).
"""

import functools
import unicodedata

TEXT_MAX = 80
ESCAPED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


@functools.lru_cache(maxsize=8192)
def _escape(c: str) -> str:
    if c == "\n":
        return "⏎"
    if c in ('"', "\\"):
        return "\\" + c
    if unicodedata.category(c) in ESCAPED_CATEGORIES:
        code = ord(c)
        return f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"
    return c


def safe_text(text: str, limit: int = TEXT_MAX) -> str:
    """One printable line, at most `limit` characters; an escape sequence is never cut in half.

    Only the first `limit` characters are ever escaped (each yields at least one output character), so long
    hostile text costs no more than short text.
    """
    if limit < 1:
        raise ValueError("limit must be >= 1")
    if text.isprintable() and '"' not in text and "\\" not in text:  # fast path: most labels
        return text if len(text) <= limit else text[: limit - 1] + "…"
    pieces = [_escape(c) for c in text[:limit]]
    if len(text) <= limit and sum(map(len, pieces)) <= limit:
        return "".join(pieces)
    out, used = [], 0
    for piece in pieces:
        if used + len(piece) > limit - 1:
            break
        out.append(piece)
        used += len(piece)
    return "".join(out) + "…"
