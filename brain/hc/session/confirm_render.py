"""Terminal rendering of a must-approve confirmation (F043, spec S-5).

Every untrusted string (agent name, app name, target label, text) is escaped for the terminal before it is
shown: the backslash becomes `\\\\`, and every character in Unicode categories Cc, Cf, Zl, Zp (plus
Cs, Co, Cn, which a terminal may draw as anything) becomes `\\xNN`, `\\uNNNN` or `\\U000NNNNN`. That
covers ESC/CSI sequences, CR, tab, C1 controls, bidi overrides and isolates, zero-width and tag
characters. Only `\\n` in the text survives, and each text line is prefixed with `│ ` so text can't
fake the prompt line.
Text is shown in full or not at all: above TEXT_LIMIT bytes of UTF-8 the confirmation is cancelled.
Persona wording comes later (F112) and never changes what is shown here.
"""

import functools
import unicodedata
from typing import Final

from hc.session.confirm_types import TIMEOUT_S, CancelReason, ConfirmRequest

TEXT_LIMIT: Final = 64 * 1024  # bytes of UTF-8, per untrusted string
ESCAPED_CATEGORIES: Final = frozenset({"Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"})
HEADER: Final = "── confirmation needed ─────────────────────"
PROMPT: Final = f"Approve? [y/N] ({TIMEOUT_S:.0f} s, anything else cancels) "
TOO_LARGE: Final = "Confirmation cancelled: the text is too large to review."
NOTICES: Final = {
    CancelReason.TIMEOUT: "Confirmation timed out: cancelled.",
    CancelReason.STOPPED: "Confirmation cancelled: stopped.",
    CancelReason.OTHER: "Confirmation cancelled.",
}


@functools.lru_cache(maxsize=4096)
def _escape_char(c: str) -> str:
    if c == "\\":
        return "\\\\"
    if unicodedata.category(c) not in ESCAPED_CATEGORIES:
        return c
    code = ord(c)
    if code <= 0xFF:
        return f"\\x{code:02x}"
    return f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"


def _escape(text: str, keep_newline: bool) -> str:
    if text.isprintable() and "\\" not in text:  # fast path: most text
        return text
    return "".join("\n" if c == "\n" and keep_newline else _escape_char(c) for c in text)


def escape_field(value: str) -> str:
    """One terminal-inert line: a newline is escaped too."""
    return _escape(value, keep_newline=False)


def escape_text(text: str) -> str:
    """Terminal-inert text that keeps its line breaks."""
    return _escape(text, keep_newline=True)


def too_large(value: str) -> bool:
    return len(value) > TEXT_LIMIT or len(value.encode("utf-8", "surrogatepass")) > TEXT_LIMIT


def _count(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def render(request: ConfirmRequest) -> str | None:
    """The whole confirmation ending in the prompt (no trailing newline), or None if too large to review."""
    if too_large(request.text) or too_large(request.target_label):
        return None
    agent = escape_field(request.agent.name)
    app = escape_field(request.app.name)
    target = escape_field(request.target_label)
    lines = escape_text(request.text).split("\n")
    out = [
        HEADER,
        f"agent:  {agent} ({request.agent.id})",
        f"app:    {app} ({request.app.bundle_id})",
        f"target: {target}",
        "text:",
        *(f"│ {line}" for line in lines),
        f"── {agent} · {app} · {target} · {_count(len(lines), 'line')} · {_count(len(request.text), 'char')}",
        PROMPT,
    ]
    return "\n".join(out)
