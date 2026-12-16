"""Element table: the compact, one-line-per-element view of a window the planner sees (plan.md 4.1).

Every piece of screen text is made printable and single-line here (newline -> ⏎, other control, format,
surrogate and line-separator characters -> \\uXXXX or \\U000XXXXX, quotes and backslashes escaped), then
cut to 80 characters without splitting an escape. Secure elements (flag or AXSecureTextField role) never show
anything but their frame. Fencing the table as untrusted data is F014.
"""

import functools
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from hc.wire.observe import ObservationBody

MAX_ROWS = 400
TEXT_MAX = 80
FLAG_ORDER = ("editable", "focused", "selected", "expanded", "offscreen")
ROLE_ALIASES = {
    "AXButton": "button", "AXTextArea": "text", "AXTextField": "field", "AXSearchField": "search",
    "AXStaticText": "label", "AXRow": "row", "AXCell": "cell", "AXCheckBox": "checkbox",
    "AXRadioButton": "radio", "AXPopUpButton": "popup", "AXMenuItem": "menuitem", "AXLink": "link",
    "AXImage": "image", "AXGroup": "group", "AXList": "list", "AXTable": "table", "AXOutline": "outline",
    "AXTabGroup": "tabs", "AXSlider": "slider", "AXComboBox": "combo", "AXWebArea": "web",
}  # fmt: skip
CAPABILITY = {"ax_rich": "rich", "ax_partial": "partial", "opaque": "opaque"}
SECURE_ROLES = frozenset({"AXSecureTextField"})
_REF = re.compile(r"e[0-9]{1,6}")
ESCAPED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


@dataclass(frozen=True, slots=True)
class Row:
    ref: str
    role: str
    label: str | None = None
    value: str | None = None
    near: str | None = None
    frame: tuple[int, int, int, int] = (0, 0, 0, 0)
    flags: frozenset[str] = frozenset({"enabled"})
    secure: bool = False
    fingerprint: str = ""  # echoed back in act (plan 4.1); never rendered

    def __post_init__(self) -> None:
        """Rows may be built directly (tests, fakes), so the parts rendered unescaped are validated here."""
        if not isinstance(self.ref, str) or not _REF.fullmatch(self.ref):
            raise ValueError("Row.ref must be e<1-6 digits>")
        if len(self.frame) != 4 or any(not isinstance(v, int) or isinstance(v, bool) for v in self.frame):
            raise ValueError("Row.frame must be four ints")


@dataclass(frozen=True, slots=True)
class ElementTable:
    gen: int
    app_name: str
    window_title: str | None
    has_window: bool
    reach: str
    capability: str
    rows: tuple[Row, ...] = field(default_factory=tuple)
    truncated: bool = False

    @classmethod
    def from_observation(cls, body: ObservationBody) -> ElementTable:
        rows = tuple(
            Row(e.ref, e.role, e.label, e.value, e.near, (e.frame.x, e.frame.y, e.frame.w, e.frame.h),
                frozenset(e.flags), e.secure, e.fingerprint)
            for e in body.elements
        )  # fmt: skip
        title = body.window.title if body.window else None
        return cls(body.gen, body.app.name, title, body.window is not None, body.reach, body.capability, rows,
                   body.truncated)  # fmt: skip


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


def _quoted(text: str) -> str:
    return f'"{safe_text(text)}"'


def _role(role: str) -> str:
    alias = ROLE_ALIASES.get(role) or (role[2:] if role.startswith("AX") else role).lower()
    return safe_text(alias, 20)


def _frame(frame: tuple[int, int, int, int]) -> str:
    x, y, w, h = frame
    return f"[{x},{y} {w}x{h}]"


def render_row(row: Row) -> str:
    if row.secure or row.role in SECURE_ROLES:
        return f"{row.ref}  secure  (redacted)  {_frame(row.frame)}"
    parts = [row.ref, _role(row.role)]
    if row.label:
        parts.append(_quoted(row.label))
    if row.value:
        parts.append(f"value:{_quoted(row.value)}")
    if row.near and not row.label:
        parts.append(f"near:{_quoted(row.near)}")
    parts.append(_frame(row.frame))
    flags = [f for f in FLAG_ORDER if f in row.flags]
    if "enabled" not in row.flags:
        flags.append("disabled")
    if flags:
        parts.append(" ".join(flags))
    return "  ".join(parts)


def _header(table: ElementTable, shown: int, total: int) -> str:
    if not table.has_window:
        window = "window none"
    else:
        window = f"window {_quoted(table.window_title)}" if table.window_title else "window (untitled)"
    ax = CAPABILITY.get(table.capability, safe_text(table.capability, 20))
    reach = safe_text(table.reach, 20)
    head = (f"app {safe_text(table.app_name)} · {window} · gen {table.gen} · reach {reach} · ax {ax}"
            f" · {shown} shown (list rows: visible only)")  # fmt: skip
    if total > MAX_ROWS:
        head += f" · truncated ({total} elements, showing {MAX_ROWS})"
    if table.truncated:
        head += " · truncated (walk stopped early)"
    return head


def render(table: ElementTable) -> str:
    rows: Iterable[Row] = table.rows[:MAX_ROWS]
    lines = [render_row(row) for row in rows]
    return "\n".join([_header(table, len(lines), len(table.rows)), *lines]) + "\n"
