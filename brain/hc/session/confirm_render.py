"""Terminal rendering of a must-approve confirmation (F043, spec S-5).

Every untrusted string (agent name, app name, target label, text) is escaped for the terminal before it is
shown: the backslash becomes `\\\\`, and every character in Unicode categories Cc, Cf, Zl, Zp (plus
Cs, Co, Cn, which a terminal may draw as anything) becomes `\\xNN`, `\\uNNNN` or `\\U000NNNNN`. That
covers ESC/CSI sequences, CR, tab, C1 controls, bidi overrides and isolates, zero-width and tag
characters. Only `\\n` in the text survives.
Single-line fields also escape blank look-alikes: every Zs character except U+0020, the Hangul fillers,
U+2800 and variation selectors, so a field can't pad itself out to look like two fields.
Everywhere, at most MARK_CAP combining marks (Mn/Me) stay on one base character; the rest of the run
becomes one MARKS marker, so stacked marks can't draw over the lines around them.
Every line is hard-wrapped at the terminal width (default 80), counting every non-ASCII character as
2 columns. Text lines and every continuation line start with `│ `, so no untrusted string can start a
visual line that looks like a footer or the prompt.
Text is shown in full or not at all: above TEXT_LIMIT bytes of UTF-8 the confirmation is cancelled.
Persona wording comes later (F112) and never changes what is shown here.
"""

import functools
import unicodedata
from typing import Final

from hc.session.confirm_types import TIMEOUT_S, CancelReason, ConfirmRequest

TEXT_LIMIT: Final = 64 * 1024  # bytes of UTF-8, per untrusted string
ESCAPED_CATEGORIES: Final = frozenset({"Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"})
FIELD_BLANKS: Final = frozenset(
    {0x115F, 0x1160, 0x3164, 0xFFA0, 0x2800, 0x180B, 0x180C, 0x180D, 0x180F}
    | set(range(0xFE00, 0xFE10))
    | set(range(0xE0100, 0xE01F0))
)
MARK_CAP: Final = 4
MARKS: Final = "[+marks]"
DEFAULT_WIDTH: Final = 80
MIN_WIDTH: Final = 20
BAR: Final = "│ "
HEADER: Final = "── confirmation needed ─────────────────────"
PROMPT: Final = f"Approve? [y/N] ({TIMEOUT_S:.0f} s, anything else cancels) "
TOO_LARGE: Final = "Confirmation cancelled: the text is too large to review."
NOTICES: Final = {
    CancelReason.TIMEOUT: "Confirmation timed out: cancelled.",
    CancelReason.STOPPED: "Confirmation cancelled: stopped.",
    CancelReason.OTHER: "Confirmation cancelled.",
}


def _code(c: str) -> str:
    code = ord(c)
    if code <= 0xFF:
        return f"\\x{code:02x}"
    return f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"


@functools.lru_cache(maxsize=4096)
def _escape_char(c: str, field: bool) -> str:
    if c == "\\":
        return "\\\\"
    category = unicodedata.category(c)
    if category in ESCAPED_CATEGORIES:
        return _code(c)
    if field and ((category == "Zs" and c != " ") or ord(c) in FIELD_BLANKS):
        return _code(c)
    return c


def _tokens(value: str, *, field: bool) -> list[str]:
    """Escaped pieces, one per input character (marks beyond the cap collapse into one MARKS piece)."""
    out: list[str] = []
    marks = 0
    for c in value:
        if c == "\n" and not field:
            out.append("\n")
            marks = 0
            continue
        piece = _escape_char(c, field)
        if piece == c and unicodedata.category(c) in ("Mn", "Me"):
            marks += 1
            if marks <= MARK_CAP:
                out.append(c)
            elif marks == MARK_CAP + 1:
                out.append(MARKS)
            continue
        marks = 0
        out.append(piece)
    return out


def escape_field(value: str) -> str:
    """One terminal-inert line: a newline and blank look-alikes are escaped too."""
    return "".join(_tokens(value, field=True))


def escape_text(text: str) -> str:
    """Terminal-inert text that keeps its line breaks."""
    return "".join(_tokens(text, field=False))


@functools.lru_cache(maxsize=4096)
def _columns(piece: str) -> int:
    """A conservative column estimate: ASCII 1, combining marks 0 (capped per base), anything else 2.

    Over-estimating only wraps early; under-estimating (emoji presentation, East Asian ambiguous width)
    would let the terminal wrap again and start a visual row with untrusted text.
    """
    return sum(0 if unicodedata.category(c) in ("Mn", "Me") else 1 if c.isascii() else 2 for c in piece)


def _fit(pieces: list[str], first: str, width: int) -> list[str]:
    """Hard-wrap pieces (never splitting one) into lines of at most `width` columns.

    The first line starts with `first`; every continuation line starts with BAR.
    """
    lines: list[str] = []
    start = _columns(first)
    current, used = [first], start
    for piece in pieces:
        cols = _columns(piece)
        if used + cols > width and used > start:
            lines.append("".join(current))
            start = _columns(BAR)
            current, used = [BAR], start
        current.append(piece)
        used += cols
    lines.append("".join(current))
    return lines


def too_large(request: ConfirmRequest) -> bool:
    return any(
        len(value) > TEXT_LIMIT or len(value.encode("utf-8", "surrogatepass")) > TEXT_LIMIT
        for value in (request.text, request.target_label)
    )


def _count(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def render(request: ConfirmRequest, width: int = DEFAULT_WIDTH) -> str | None:
    """The whole confirmation ending in the prompt (no trailing newline), or None if too large to review."""
    if too_large(request):
        return None
    width = max(MIN_WIDTH, width)
    agent = _tokens(request.agent.name, field=True)
    app = _tokens(request.app.name, field=True)
    target = _tokens(request.target_label, field=True)
    text = _tokens(request.text, field=False)
    text_lines: list[list[str]] = [[]]
    for piece in text:
        if piece == "\n":
            text_lines.append([])
        else:
            text_lines[-1].append(piece)
    dot = list(" · ")
    footer = [*list("── "), *agent, *dot, *app, *dot, *target, *dot]
    footer += list(f"{_count(len(text_lines), 'line')} · {_count(len(request.text), 'char')}")
    out = [HEADER]
    out += _fit([*agent, *list(f" ({request.agent.id})")], "agent:  ", width)
    out += _fit([*app, *list(f" ({request.app.bundle_id})")], "app:    ", width)
    out += _fit(target, "target: ", width)
    out.append("text:")
    for line in text_lines:
        out += _fit(line, BAR, width)
    out += _fit(footer, "", width)
    out.append(PROMPT)
    return "\n".join(out)
