"""The policy table's loader, floors and drift guards (docs/policy.md, ADR 0074).

- The loader refuses a file that leaves a cell out, names an unknown kind or situation, or lowers a floor.
- docs/policy.md carries exactly the rendered table (hc.safety.policy_doc).
- Every rule id the gate can report (tests/unit/safety/rule_ids.py, itself checked against every rule-id
  literal in hc/safety) is named by the table, and every id the table names is one the gate can report.
- The send tap and the ADR 0067 switches are the table's cells; computer-use members can only raise a kind.
"""

import re
from pathlib import Path

import pytest

from hc.safety.confirm_rules import Asks, default_rules, from_policy
from hc.safety.gate import Outcome
from hc.safety.policy import (
    ASK_FLOOR,
    CU_KINDS,
    DENY_FLOOR,
    Cell,
    Kind,
    Situation,
    decide,
    default_policy,
    parse_policy,
    read_policy_text,
)
from hc.safety.policy_doc import BEGIN, END, render
from hc.safety.policy_kinds import key_kind
from hc.safety.rule_error import RulesError
from unit.safety.rule_ids import KNOWN_RULE_IDS

ROOT = Path(__file__).parents[3]
TEXT = read_policy_text()
TABLE = default_policy()
EXTRA_IDS = {"focus_change.ask_first", "always_confirm.grant", "launch.lookalike", "launch.ambiguous",
             "launch.unknown", "policy.ordinary", "policy.search",
             "policy.trash_few"}  # fmt: skip  # not in rule_ids.py


def test_every_cell_is_filled_and_the_kinds_are_complete() -> None:
    assert sorted(TABLE.kinds) == sorted(Kind) and set(TABLE.rows) == set(Situation)
    for row in TABLE.rows.values():
        assert set(row.cells) == set(Kind)


@pytest.mark.parametrize("situation", sorted(DENY_FLOOR))
def test_a_deny_floor_cell_cannot_be_lowered(situation: Situation) -> None:
    for kind in sorted(DENY_FLOOR[situation]):
        for weaker in ("ask", "allow", "na"):
            doctored = _set_cell(situation, kind, weaker)
            with pytest.raises(RulesError):
                parse_policy(doctored)


@pytest.mark.parametrize("situation", sorted(ASK_FLOOR))
def test_an_ask_floor_cell_cannot_be_lowered(situation: Situation) -> None:
    for kind in sorted(ASK_FLOOR[situation]):
        for weaker in ("allow", "na"):
            with pytest.raises(RulesError):
                parse_policy(_set_cell(situation, kind, weaker))


def _set_cell(situation: Situation, kind: Kind, outcome: str) -> str:
    """The shipped text with one cell forced through an explicit list (and taken out of the others)."""
    start = TEXT.index(f"[situation.{situation.value}]\n")
    end = TEXT.find("\n[situation.", start + 1)
    end = TEXT.index("\n[cross_cutting]") if end == -1 else end
    block = TEXT[start:end]
    block = re.sub(rf'"{kind.value}",? ?', "", block)
    block = block.replace("\nrest = ", f'\n{outcome} = ["{kind.value}"]\nrest = ', 1)
    block = re.sub(rf'\n{outcome} = \[(.*)\]\n{outcome} = \["{kind.value}"\]',
                   rf'\n{outcome} = [\1, "{kind.value}"]', block)  # fmt: skip
    return TEXT[:start] + block + TEXT[end:]


def test_the_set_cell_helper_really_changes_one_cell() -> None:
    got = parse_policy(_set_cell(Situation.ORDINARY, Kind.SCROLL, "ask"))
    assert got.cell(Kind.SCROLL, Situation.ORDINARY) is Cell.ASK
    assert got.cell(Kind.CLICK, Situation.ORDINARY) is Cell.ALLOW


@pytest.mark.parametrize("bad", [
    'kinds = ["open_app"]',  # kinds incomplete
    "[situation.made_up]\nid = \"policy.x\"\ntitle = \"x\"\nfacts = \"x\"\nrest = \"allow\"",
    "version = 2",
])  # fmt: skip
def test_malformed_files_are_refused(bad: str) -> None:
    if bad.startswith("kinds"):
        text = re.sub(r"kinds = \[[^\]]*\]", bad, TEXT, count=1)
    elif bad.startswith("version"):
        text = TEXT.replace("version = 1", bad, 1)
    else:
        text = TEXT.replace("\n[cross_cutting]", f"\n{bad}\n\n[cross_cutting]", 1)
    with pytest.raises(RulesError):
        parse_policy(text)


def test_an_unknown_kind_in_a_row_is_refused() -> None:
    with pytest.raises(RulesError):
        parse_policy(TEXT.replace('ask = ["return"]', 'ask = ["return", "teleport"]', 1))


def test_docs_policy_md_carries_exactly_the_rendered_table() -> None:
    doc = (ROOT / "docs/policy.md").read_text(encoding="utf-8")
    assert BEGIN in doc and END in doc, "docs/policy.md lost its policy-table markers"
    section = doc[doc.index(BEGIN) : doc.index(END) + len(END)]
    assert section == render(), (
        "docs/policy.md drifted from rules/policy.toml: uv run python -m hc.safety.policy_doc"
    )


def test_every_gate_rule_id_is_in_the_table_and_back() -> None:
    named = TABLE.rule_ids()
    assert named >= KNOWN_RULE_IDS, sorted(KNOWN_RULE_IDS - named)
    assert named <= KNOWN_RULE_IDS | EXTRA_IDS, sorted(named - KNOWN_RULE_IDS - EXTRA_IDS)


def test_every_table_id_is_a_literal_in_the_code() -> None:
    code = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "brain/hc/safety").rglob("*.py"))
    code += (ROOT / "brain/hc/safety/rules/risk.toml").read_text(encoding="utf-8")
    code += (ROOT / "brain/hc/safety/rules/hard_deny.toml").read_text(encoding="utf-8")
    floor_words = {f"name_floor.{w}" for w in ("send", "delete", "pay", "submit")}  # built from the word list
    for rule in TABLE.rule_ids() - floor_words:
        assert f'"{rule}"' in code, rule


def test_the_send_tap_and_the_adr_0067_switches_are_table_cells() -> None:
    send, asks = from_policy()
    assert send is True and asks == Asks(False, False, False, False, False)
    assert (default_rules().send_taps, default_rules().asks) == (send, asks)
    doctored = parse_policy(_set_cell(Situation.DELETE_CONTROL, Kind.CLICK, "ask"))
    assert from_policy(doctored)[1].delete is True


def test_confirm_toml_holds_no_switches() -> None:
    text = (ROOT / "brain/hc/safety/rules/confirm.toml").read_text(encoding="utf-8")
    assert not re.search(r"^\[asks\]", text, re.M) and not re.search(r"^tap\s*=", text, re.M)


def test_a_computer_use_member_can_only_raise() -> None:
    for situation in Situation:
        for base in Kind:
            for member in CU_KINDS.values():
                both = decide((base, member), (situation,))
                alone = decide((base,), (situation,))
                order = {Outcome.ALLOW: 0, Outcome.CONFIRM_MUST: 1, Outcome.DENY: 2}
                assert order[both.outcome] >= order[alone.outcome]


@pytest.mark.parametrize(("combo", "kind"), [
    ("return", Kind.RETURN), ("cmd+return", Kind.RETURN), ("enter", Kind.RETURN), ("escape", Kind.ESCAPE),
    ("tab", Kind.ESCAPE), ("shift+tab", Kind.ESCAPE), ("down", Kind.ESCAPE), ("cmd+w", Kind.CLOSE),
    ("cmd+shift+w", Kind.CLOSE), ("cmd+q", Kind.QUIT), ("cmd+tab", Kind.SWITCH_APP),
    ("ctrl+right", Kind.SWITCH_APP),
    ("cmd+l", Kind.SHORTCUT), ("ctrl+tab", Kind.SHORTCUT), ("a", Kind.TYPE), ("shift+a", Kind.TYPE),
    ("delete", Kind.TYPE), ("cmd+v", Kind.TYPE), ("cmd+x", Kind.TYPE), ("space", Kind.KEY),
    ("cmd+b", Kind.KEY),
    ("f8", Kind.KEY), ("cmd+space", Kind.KEY), ("nonsense+key", Kind.KEY), ("cmd+down", Kind.KEY),
])  # fmt: skip
def test_key_kinds(combo: str, kind: Kind) -> None:
    assert key_kind(combo) is kind


def test_no_situation_is_the_ordinary_row_and_ordinary_allows_a_click() -> None:
    assert decide((Kind.CLICK,), ()).outcome is Outcome.ALLOW
    assert decide((Kind.RETURN,), ()).outcome is Outcome.CONFIRM_MUST  # a Return it can't place is a send
