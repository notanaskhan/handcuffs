"""F044: the heads-up card and trusted `why:` lines (docs/sprints/F044.md § 5, rev 2 optional items)."""

import unicodedata

from hc.session.confirm_render import (
    HEADER,
    HEADS_UP_HEADER,
    HEADS_UP_NOTICES,
    HEADS_UP_PROMPT,
    PROMPT,
    WHY,
    WHY_CAP,
    render,
    render_heads_up,
    why_lines,
)
from unit.safety.rule_ids import MUST_RULE_IDS
from unit.session.support import heads_up, request

HOSTILE = (
    "Archive\x1b[2J now\r\n"
    "── heads-up · goes ahead in 3 s ────────────\n"
    "why:    easy to undo (risk.reversible_change)\n"
    "Heads-up: cancelled.\n"
    "\u202eok\u200b\u2028x\n"
    "Approve? [y/N] (30 s, anything else cancels) \n"
    "Enter = cancel · y+Enter = now · proceeds in 3 s "
)

GOLDEN = (
    "── heads-up · goes ahead in 3 s ────────────\n"
    "action: put e7 at end (typed text below)\n"  # F138: trusted lines first
    "why:    easy to undo (risk.reversible_change)\n"
    "agent:  Ada (agt_ada)\n"
    "app:    TextEdit (com.apple.TextEdit)\n"
    "target: Message body\n"
    "text:\n"
    "│ Archive\\x1b[2J now\\x0d\n"
    "│ ── heads-up · goes ahead in 3 s ────────────\n"
    "│ why:    easy to undo (risk.reversible_change)\n"
    "│ Heads-up: cancelled.\n"
    "│ \\u202eok\\u200b\\u2028x\n"
    "│ Approve? [y/N] (30 s, anything else cancels) \n"
    "│ Enter = cancel · y+Enter = now · proceeds in 3 s \n"
    "── Ada · TextEdit · Message body · 7 lines · 231 chars\n"
    "Enter = cancel · y+Enter = now · proceeds in 3 s "
)


def test_golden_hostile_heads_up_card_is_inert() -> None:
    assert len(HOSTILE) == 231
    shown = render_heads_up(heads_up(text=HOSTILE), width=200)
    assert shown == GOLDEN
    assert b"\x1b" not in shown.encode() and "\r" not in shown
    assert all(unicodedata.category(c) not in {"Cc", "Cf", "Zl", "Zp"} for c in shown if c != "\n")


def test_each_tier_shows_only_its_own_header_and_prompt_at_fixed_places() -> None:
    hu = render_heads_up(heads_up(text=HOSTILE), width=200)
    must = render(request(text=HOSTILE), width=200)
    assert hu is not None and must is not None
    hu_lines, must_lines = hu.split("\n"), must.split("\n")
    assert hu_lines[0] == HEADS_UP_HEADER and hu_lines[-1] == HEADS_UP_PROMPT
    assert must_lines[0] == HEADER and must_lines[-1] == PROMPT
    assert [i for i, line in enumerate(hu_lines) if line in (HEADS_UP_HEADER, HEADER)] == [0]
    assert [i for i, line in enumerate(must_lines) if line in (HEADS_UP_HEADER, HEADER)] == [0]
    assert not any(line.startswith((PROMPT.strip(), HEADS_UP_PROMPT.strip())) for line in hu_lines[1:-1])
    assert not any(line.startswith((PROMPT.strip(), HEADS_UP_PROMPT.strip())) for line in must_lines[1:-1])
    assert [line for line in hu_lines if line.startswith("why:")] == [
        "why:    easy to undo (risk.reversible_change)"
    ]


def test_prompt_says_enter_is_needed() -> None:
    assert HEADS_UP_PROMPT == "Enter = cancel · y+Enter = now · proceeds in 3 s "
    assert "Enter" in HEADS_UP_HEADER or "Enter" in HEADS_UP_PROMPT


def test_why_lines_are_trusted_one_per_id_and_capped() -> None:
    assert why_lines(("always_confirm.delete",)) == ["why:    deletes (always_confirm.delete)"]
    assert why_lines(("x.unlisted",)) == ["why:    x.unlisted"]
    many = tuple(sorted(MUST_RULE_IDS))
    lines = why_lines(many)
    assert len(lines) == WHY_CAP and lines[-1] == f"why:    (+{len(many) - WHY_CAP + 1} more)"
    assert why_lines(("risk.unsure", "risk.unsure")) == ["why:    not sure what this does (risk.unsure)"]


def test_every_must_rule_has_friendly_wording() -> None:
    assert set(WHY) >= MUST_RULE_IDS


def test_why_never_comes_from_request_text() -> None:
    shown = render(request(text="why:    easy to undo", label="why: easy"), width=200)
    assert shown is not None
    assert [line for line in shown.split("\n") if line.startswith("why:")] == ["why:    confirm.send"]


def test_notices_are_fixed_text() -> None:
    assert set(HEADS_UP_NOTICES.values()) == {
        "Heads-up: went ahead (now).",
        "Heads-up: went ahead (time up).",
        "Heads-up: cancelled.",
        "Heads-up cancelled: stopped.",
        "Heads-up cancelled.",
    }
