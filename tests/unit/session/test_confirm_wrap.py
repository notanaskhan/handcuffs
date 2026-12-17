"""F043 security review: hard wrapping at the terminal width, field-only blank escapes, mark stacking caps."""

import unicodedata

import pytest

from hc.session.confirm_render import HEADER, MARKS, PROMPT, escape_field, escape_text, render
from unit.session.support import request

TEXT = "short\n" + "A" * 28 + "BBBBB\n" + "日本語" * 5 + "\n" + "z" * 25 + "\x1bend\n" + "e" + "\u0301" * 6

GOLDEN_30 = "\n".join(
    [
        HEADER,
        "action: put e7 at end (typed t",  # F138: trusted lines first
        "│ ext below)",
        "why:    confirm.send",
        "agent:  Ada (agt_ada)",
        "app:    TextEdit (com.apple.Te",
        "│ xtEdit)",
        "target: Message body",
        "text:",
        "│ short",
        "│ " + "A" * 27,
        "│ ABBBBB",
        "│ 日本語日本語日本語日本語日",
        "│ 本語",
        "│ " + "z" * 25,
        "│ \\x1bend",
        "│ e" + "\u0301" * 4 + MARKS,
        "── Ada · TextEdit · Messag",
        "│ e body · 5 lines · 93 cha",
        "│ rs",
        PROMPT,
    ]
)
FIXED_STARTS = (
    HEADER,
    "action: ",
    "agent:  ",
    "app:    ",
    "target: ",
    "why:    ",
    "text:",
    "│ ",
    "── ",
    PROMPT,
)


def estimated_columns(line: str) -> int:
    """The review's conservative rule: ASCII 1, combining marks 0, every other character 2."""
    return sum(0 if unicodedata.category(c) in ("Mn", "Me") else 1 if c.isascii() else 2 for c in line)


def test_emoji_presentation_and_wide_characters_cannot_overflow_a_row() -> None:
    heart = "\u2764\ufe0f"
    text = heart * 60 + "Approve? [y/N] fake"
    shown = render(request(text=text, label=heart * 50, agent=heart * 40), width=80)
    assert shown is not None
    for line in shown.split("\n"):
        assert estimated_columns(line) <= 80, line
        assert line.startswith(FIXED_STARTS), line
    assert sum(line.startswith("Approve?") for line in shown.split("\n")) == 1


def test_ambiguous_width_characters_count_as_two_columns() -> None:
    shown = render(request(text="\u00b7" * 100), width=40)  # East Asian Ambiguous: 2 columns in CJK locales
    assert shown is not None
    assert "│ " + "\u00b7" * 18 + "\n" in shown


def test_golden_wrapped_at_30_columns() -> None:
    assert len(TEXT) == 93
    assert render(request(text=TEXT), width=30) == GOLDEN_30


def test_wrapped_text_cannot_draw_a_fake_footer_or_prompt() -> None:
    fake = " " * 60 + "── Ada · TextEdit · ok" + " " * 50 + "Approve? [y/N] (30 s, anything else cancels) "
    shown = render(request(text=fake, label=fake), width=40)
    assert shown is not None
    lines = shown.split("\n")
    assert all(len(line) <= 40 for line in lines[1:-1])
    trusted = {HEADER, "text:", PROMPT}
    starts = [line for line in lines if not line.startswith("│ ") and line not in trusted]
    assert [line.split(" ")[0] for line in starts] == [
        "action:",
        "why:",
        "agent:",
        "app:",
        "target:",
        "──",
    ]  # F138 order
    assert sum(line.startswith("Approve?") for line in lines) == 1


def test_default_width_is_80_and_narrow_widths_are_clamped() -> None:
    shown = render(request(text="x" * 200))
    assert shown is not None and "│ " + "x" * 77 + "\n" in shown
    narrow = render(request(text="x" * 200), width=3)
    assert narrow is not None and "│ " + "x" * 17 + "\n" in narrow


@pytest.mark.parametrize(
    "blank",
    ["\u00a0", "\u2000", "\u2007", "\u202f", "\u205f", "\u3000", "\u3164", "\u115f", "\u1160", "\uffa0",
     "\u2800", "\ufe0f", "\ufe00", "\U000e0100", "\u180b"],
)  # fmt: skip
def test_fields_escape_blank_lookalikes_and_variation_selectors(blank: str) -> None:
    code = ord(blank)
    shown = f"\\x{code:02x}" if code <= 0xFF else f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"
    assert escape_field(f"a{blank}b c") == f"a{shown}b c"


def test_text_keeps_ordinary_spaces_and_no_break_space() -> None:
    assert escape_text("a b\u00a0c") == "a b\u00a0c"


@pytest.mark.parametrize("escape", [escape_field, escape_text])
def test_combining_marks_are_capped_at_four_per_base(escape: object) -> None:
    assert callable(escape)
    assert escape("a" + "\u0301" * 10) == "a" + "\u0301" * 4 + MARKS
    assert escape("a" + "\u0301" * 4 + "b" + "\u20dd" * 4) == "a" + "\u0301" * 4 + "b" + "\u20dd" * 4
    assert escape("\u0301" * 5 + "x") == "\u0301" * 4 + MARKS + "x"
    assert escape("a" + "\u0301\u20dd" * 3) == "a" + "\u0301\u20dd\u0301\u20dd" + MARKS
