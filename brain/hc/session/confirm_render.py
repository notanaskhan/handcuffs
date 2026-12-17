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
`why:` lines are trusted: built from the gate's rule ids (pattern-checked) through a fixed table, one line per
id, at most WHY_CAP, never from screen text.
Heads-up cards (F044) have their own header and prompt, which state the countdown and that Enter is needed
(the terminal stays in canonical mode: no Enter, no answer). The countdown is stated, not redrawn.
Persona wording comes later (F112) and never changes what is shown here.
"""

import functools
import unicodedata
from typing import Final

from hc.safety.tiers import Proceed
from hc.session.confirm_types import COUNTDOWN_S, TIMEOUT_S, CancelReason, ConfirmRequest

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
HEADS_UP_HEADER: Final = f"── heads-up · goes ahead in {COUNTDOWN_S:.0f} s ────────────"
HEADS_UP_PROMPT: Final = f"Enter = cancel · y+Enter = now · proceeds in {COUNTDOWN_S:.0f} s "
HEADS_UP_NOTICES: Final[dict[object, str]] = {
    Proceed.NOW: "Heads-up: went ahead (now).",
    Proceed.EXPIRY: "Heads-up: went ahead (time up).",
    CancelReason.DECLINED: "Heads-up: cancelled.",
    CancelReason.OTHER_INPUT: "Heads-up: cancelled.",
    CancelReason.TIMEOUT: "Heads-up: cancelled.",
    CancelReason.STOPPED: "Heads-up cancelled: stopped.",
    CancelReason.OTHER: "Heads-up cancelled.",
}
WHY_CAP: Final = 4
WHY: Final = {
    "always_confirm.send": "sends",
    "always_confirm.delete": "deletes",
    "always_confirm.quit": "quits an app",
    "always_confirm.spend": "spends money",
    "always_confirm.credential": "enters a credential",
    "always_confirm.newline": "typed text has a line break",
    "always_confirm.uncertain": "not sure what this does",
    "always_confirm.non_english_ui": "button language not checked",
    "always_confirm.non_english_field": "field language not checked",
    "always_confirm.grant": "grants access or runs something",
    "name_floor.send": "target is named Send",
    "name_floor.delete": "target is named Delete",
    "name_floor.pay": "target is named Pay",
    "name_floor.submit": "target is named Submit",
    "name_floor.unknown": "target name unclear",
    "name_floor.oversized": "target name too long to check",
    "risk.reversible_change": "easy to undo",
    "risk.select_all_erase": "erases a selection",
    "risk.high_risk_app": "high-risk app",
    "risk.unsure": "not sure what this does",
    "risk.error": "risk check failed",
    "risk.model_ask": "the decision model asks",
}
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


def why_lines(rule_ids: tuple[str, ...]) -> list[str]:
    """One trusted line per rule id (fixed wording, the id itself as fallback), at most WHY_CAP."""
    pieces = [f"{WHY[r]} ({r})" if r in WHY else r for r in dict.fromkeys(rule_ids)]
    if len(pieces) > WHY_CAP:
        pieces = [*pieces[: WHY_CAP - 1], f"(+{len(pieces) - WHY_CAP + 1} more)"]
    return [f"why:    {p}" for p in pieces]


def render(request: ConfirmRequest, width: int = DEFAULT_WIDTH) -> str | None:
    """The whole confirmation ending in the prompt (no trailing newline), or None if too large to review."""
    return _card(request, width, HEADER, PROMPT)


def render_heads_up(request: ConfirmRequest, width: int = DEFAULT_WIDTH) -> str | None:
    """A heads-up card (F044): same fields and escaping, its own header and prompt."""
    return _card(request, width, HEADS_UP_HEADER, HEADS_UP_PROMPT)


def _card(request: ConfirmRequest, width: int, header: str, prompt: str) -> str | None:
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
    out = [header]
    out += _fit([*agent, *list(f" ({request.agent.id})")], "agent:  ", width)
    out += _fit([*app, *list(f" ({request.app.bundle_id})")], "app:    ", width)
    out += _fit(target, "target: ", width)
    for why in why_lines(request.rule_ids):
        out += _fit(list(why[8:]), why[:8], width)
    out.append("text:")
    for line in text_lines:
        out += _fit(line, BAR, width)
    out += _fit(footer, "", width)
    out.append(prompt)
    return "\n".join(out)
