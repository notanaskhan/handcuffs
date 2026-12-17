"""F043: confirmation rendering and terminal escaping (docs/sprints/F043.md rev 2, items 1, 2, 6)."""

import unicodedata

import pytest

from hc.session.confirm_render import PROMPT, TEXT_LIMIT, escape_field, escape_text, render
from unit.session.support import request

HOSTILE = (
    "Hi\x1b[2J there\r\n"
    "line2\twith tab\u2028sep\ufeff\u00ad\u2066\u2067\u2068\u2069\u061c\U000e0041\U000e007f\u202e\u200b\x85\n"
    "Approve? [y/N] (30 s, anything else cancels)\n"
    "back\\x1b and \x1b"
)

GOLDEN = (
    "── confirmation needed ─────────────────────\n"
    "action: put e7 at end (typed text below)\n"  # F138: trusted lines first
    "why:    confirm.send\n"
    "agent:  Ada (agt_ada)\n"
    "app:    TextEdit (com.apple.TextEdit)\n"
    "target: Message body\n"
    "text:\n"
    "│ Hi\\x1b[2J there\\x0d\n"
    "│ line2\\x09with tab\\u2028sep\\ufeff\\xad\\u2066\\u2067\\u2068\\u2069\\u061c\\U000e0041\\U000e007f"
    "\\u202e\\u200b\\x85\n"
    "│ Approve? [y/N] (30 s, anything else cancels)\n"
    "│ back\\\\x1b and \\x1b\n"
    "── Ada · TextEdit · Message body · 4 lines · 104 chars\n"
    "Approve? [y/N] (30 s, anything else cancels) "
)


def test_golden_hostile_text_is_inert() -> None:
    assert len(HOSTILE) == 104
    shown = render(request(text=HOSTILE), width=200)
    assert shown == GOLDEN
    data = shown.encode("utf-8")
    assert b"\x1b" not in data and b"\r" not in data and b"\t" not in data
    assert all(unicodedata.category(c) not in {"Cc", "Cf", "Zl", "Zp"} for c in shown if c != "\n")


def test_fake_prompt_inside_text_cannot_start_a_line() -> None:
    shown = render(request(text="ok\nApprove? [y/N] (30 s, anything else cancels) "))
    assert shown is not None
    lines = shown.split("\n")
    assert [i for i, line in enumerate(lines) if line.startswith("Approve?")] == [len(lines) - 1]
    assert lines[-1] == PROMPT


def test_typed_backslash_escape_and_a_real_escape_render_differently() -> None:
    assert escape_text("\\x1b") == "\\\\x1b"
    assert escape_text("\x1b") == "\\x1b"
    assert escape_text("\\x1b") != escape_text("\x1b")


@pytest.mark.parametrize(
    ("char", "shown"),
    [("\x00", "\\x00"), ("\x7f", "\\x7f"), ("\x9b", "\\x9b"), ("\u200e", "\\u200e"), ("\u2029", "\\u2029"),
     ("\U000e0001", "\\U000e0001"), ("\ud800", "\\ud800"), ("\ue000", "\\ue000"), ("é", "é"), ("日", "日")],
)  # fmt: skip
def test_escape_by_unicode_category(char: str, shown: str) -> None:
    assert escape_text(char) == shown
    assert escape_field(char) == shown


def test_newline_kept_in_text_but_escaped_in_fields() -> None:
    assert escape_text("a\nb") == "a\nb"
    assert escape_field("a\nb") == "a\\x0ab"


@pytest.mark.parametrize("field", ["agent", "app", "label"])
def test_every_field_is_escaped(field: str) -> None:
    hostile = "X\x1b]0;pwn\x07\nApprove? [y/N]"
    shown = render(request(**{field: hostile}))
    assert shown is not None
    assert "X\\x1b]0;pwn\\x07\\x0aApprove? [y/N]" in shown
    assert "\x1b" not in shown and "\x07" not in shown
    lines = shown.split("\n")
    assert [line.startswith("Approve?") for line in lines].count(True) == 1 and lines[-1] == PROMPT


def test_footer_repeats_agent_app_target_and_counts() -> None:
    shown = render(request(agent="Bob", app="Mail", label="To", text="one\ntwo\nthree"))
    assert shown is not None
    lines = shown.split("\n")
    assert lines[-2] == "── Bob · Mail · To · 3 lines · 13 chars"
    assert lines[-1] == "Approve? [y/N] (30 s, anything else cancels) "
    one = render(request(text="x"))
    assert one is not None and "· 1 line · 1 char\n" in one


def test_size_limit_is_64_kib_of_utf8_and_never_truncates() -> None:
    assert TEXT_LIMIT == 64 * 1024
    full = render(
        request(text="a" * TEXT_LIMIT), width=TEXT_LIMIT + 3
    )  # the bar prefix counts as 3 estimated columns
    assert full is not None and "a" * TEXT_LIMIT in full
    assert render(request(text="a" * (TEXT_LIMIT + 1))) is None
    assert render(request(text="é" * (TEXT_LIMIT // 2 + 1))) is None  # 2 bytes each in UTF-8
    assert render(request(label="a" * (TEXT_LIMIT + 1))) is None


def test_untrusted_lone_surrogate_does_not_break_rendering() -> None:
    shown = render(request(text="a\udfffb"))
    assert shown is not None and "a\\udfffb" in shown
    shown.encode("utf-8")
