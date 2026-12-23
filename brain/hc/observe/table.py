"""Element table: the compact, one-line-per-element view of a window the planner sees (plan.md 4.1).

Every piece of screen text is made printable and single-line here (newline -> ⏎, other control, format,
surrogate and line-separator characters -> \\uXXXX or \\U000XXXXX, quotes and backslashes escaped), then
cut to 80 characters without splitting an escape. Secure elements (flag or AXSecureTextField role) never show
anything but their frame. Fencing the table as untrusted data is F014.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from hc.core.printable import ESCAPED_CATEGORIES, TEXT_MAX, safe_text
from hc.wire.observe import ObservationBody

__all__ = [
    "ESCAPED_CATEGORIES",
    "TEXT_MAX",
    "ElementTable",
    "Row",
    "header",
    "render",
    "render_row",
    "safe_text",
]

MAX_ROWS = 400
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
_SUBROLE = re.compile(r"[A-Za-z]{1,64}")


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
    # F137: the wire `container` (never rendered). None (a row built directly) means unknown: modal.
    container: str | None = None
    # F186: the wire `subrole` and `in_web` (never rendered). None (a row built directly) means unknown: send.
    subrole: str | None = None
    in_web: bool | None = None
    window_default_button: bool | None = None  # F186 Rev 3; None (built directly): unknown, a send
    # return-smart (ADR 0072): Return-structure facts (never rendered); None (built directly): unknown.
    in_search: bool | None = None
    in_toolbar: bool | None = None
    autocomplete: bool | None = None

    def __post_init__(self) -> None:
        """Rows may be built directly (tests, fakes), so the parts rendered unescaped are validated here."""
        if not isinstance(self.ref, str) or not _REF.fullmatch(self.ref):
            raise ValueError("Row.ref must be e<1-6 digits>")
        if len(self.frame) != 4 or any(not isinstance(v, int) or isinstance(v, bool) for v in self.frame):
            raise ValueError("Row.frame must be four ints")
        if self.subrole is not None and (
            type(self.subrole) is not str or not _SUBROLE.fullmatch(self.subrole)
        ):
            raise ValueError("Row.subrole must be a role string (1-64 ASCII letters) or None")
        if self.in_web is not None and type(self.in_web) is not bool:
            raise ValueError("Row.in_web must be a bool or None")
        if self.window_default_button is not None and type(self.window_default_button) is not bool:
            raise ValueError("Row.window_default_button must be a bool or None")
        for name in ("in_search", "in_toolbar", "autocomplete"):
            fact = getattr(self, name)
            if fact is not None and type(fact) is not bool:
                raise ValueError(f"Row.{name} must be a bool or None")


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
    trimmed: int = 0  # rows left out by the prompt budget (F098); counted in the "N of M shown" header

    def __post_init__(self) -> None:
        if type(self.trimmed) is not int or self.trimmed < 0:
            raise ValueError("ElementTable.trimmed must be an int >= 0")

    @classmethod
    def from_observation(cls, body: ObservationBody) -> ElementTable:
        rows = tuple(
            Row(e.ref, e.role, e.label, e.value, e.near, (e.frame.x, e.frame.y, e.frame.w, e.frame.h),
                frozenset(e.flags), e.secure, e.fingerprint, e.container, e.subrole, e.in_web,
                e.window_default_button, e.in_search, e.in_toolbar, e.autocomplete)
            for e in body.elements
        )  # fmt: skip
        title = body.window.title if body.window else None
        return cls(body.gen, body.app.name, title, body.window is not None, body.reach, body.capability, rows,
                   body.truncated)  # fmt: skip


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


def header(table: ElementTable, shown: int, total: int) -> str:
    """The one header line. Fewer rows shown than the window has (MAX_ROWS cut or budget trimming, F098)
    reads "N of M shown"; counts and fixed words only, so screen text can't change it."""
    if not table.has_window:
        window = "window none"
    else:
        window = f"window {_quoted(table.window_title)}" if table.window_title else "window (untitled)"
    ax = CAPABILITY.get(table.capability, safe_text(table.capability, 20))
    reach = safe_text(table.reach, 20)
    count = f"{shown} shown" if shown >= total else f"{shown} of {total} shown"
    head = (f"app {safe_text(table.app_name)} · {window} · gen {table.gen} · reach {reach} · ax {ax}"
            f" · {count} (list rows: visible only)")  # fmt: skip
    if table.truncated:
        head += " · truncated (walk stopped early)"
    return head


def render(table: ElementTable) -> str:
    rows: Iterable[Row] = table.rows[:MAX_ROWS]
    lines = [render_row(row) for row in rows]
    return "\n".join([header(table, len(lines), len(table.rows) + table.trimmed), *lines]) + "\n"
