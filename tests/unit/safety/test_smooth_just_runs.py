"""F187 step 1 (spec S-4a, ADR 0055 § 1): the just-runs table through the real default gate.

Every row is allow, carries no card rule id, and the decision's reasons carry a `note:` id when a rule used
to ask (our own ids, never screen text).
"""

from collections.abc import Callable

import pytest

from hc.core.action import Verb
from hc.safety.gate import GateDecision, Mode, Outcome
from hc.safety.stages import ALWAYS_CONFIRM_RULES
from unit.safety.search_support import search
from unit.safety.smooth_support import (
    CHROME,
    MAIL,
    NOTES,
    TEXTEDIT,
    View,
    act,
    area,
    button,
    field,
    judge,
    keys,
    notes,
    put,
    tap,
)

CARD_PREFIXES = ("always_confirm.", "name_floor.", "risk.")

ROWS: dict[str, tuple[Callable[[], GateDecision], str | None]] = {
    "single-line put": (lambda: put(field("Title"), "hello"), None),
    "archive in mail": (lambda: tap(button("Archive"), MAIL), "note:risk.reversible_change"),
    "toggle in notes": (lambda: tap(button("Pinned", role="AXCheckBox"), NOTES), "note:risk.reversible_change"),
    "move to in mail": (lambda: tap(button("Move to…"), MAIL), "note:risk.reversible_change"),
    "flag in mail": (lambda: tap(button("Flag"), MAIL), "note:risk.reversible_change"),
    "newline in textedit": (lambda: put(area("Body"), "a\nb", TEXTEDIT), "note:always_confirm.newline"),
    "weiter in german": (lambda: tap(button("Weiter"), ui="de"), "note:always_confirm.non_english_ui"),
    "put with french ui": (lambda: put(field("Titre"), "bonjour", ui="fr"),
                           "note:always_confirm.non_english_field"),
    "unlabelled web button": (lambda: tap(button(None, in_web=True), CHROME, ui=None),
                              "note:always_confirm.uncertain"),
    "unlabelled field": (lambda: put(field(None), "hi"), "note:always_confirm.uncertain"),
    "plain readable button": (lambda: tap(button("Details")), None),
    "keys cmd+shift+n": (lambda: keys("cmd+shift+n", button("Details")), None),
    "search return": (lambda: keys("return", search()), None),
    "search return, in-page field": (lambda: keys("return", search(in_web=True), CHROME, ui=None),
                                     "note:always_confirm.uncertain"),
}


@pytest.mark.parametrize("row", sorted(ROWS))
def test_just_runs_row_is_allow_with_no_card(row: str) -> None:
    run, note = ROWS[row]
    d = run()
    assert d.outcome is Outcome.ALLOW, (row, d.outcome, d.rule_ids, d.reasons)
    assert not any(r.startswith(CARD_PREFIXES) for r in d.rule_ids)
    assert not set(d.rule_ids) & ALWAYS_CONFIRM_RULES
    if note is not None:
        assert note in notes(d), (row, d.reasons)


def test_launch_of_an_allowed_app_just_runs() -> None:
    a = act(Verb.LAUNCH, None, app="Target")
    d = judge(a, View())
    assert d.outcome is Outcome.ALLOW, (d.rule_ids, d.reasons)


def test_notes_are_ids_only_never_screen_text() -> None:
    secret = "Archive"  # the label must never appear in a note
    d = tap(button(secret), MAIL)
    assert all(secret.casefold() not in r.casefold() or r == "note:risk.reversible_change" for r in d.reasons)
    for r in notes(d):
        assert r.split(":", 1)[1].split(".")[0] in ("always_confirm", "risk"), r


def test_rehearsal_gives_would_allow_with_the_same_note() -> None:
    d = tap(button("Archive"), MAIL, mode=Mode.REHEARSAL)
    assert d.outcome is Outcome.REHEARSE and d.would is Outcome.ALLOW
    assert "note:risk.reversible_change" in notes(d)


def test_needs_confirm_with_a_plain_intent_on_a_readable_target_runs() -> None:
    """Was always_confirm.uncertain: an unlabelled field (readable, resolved) the classifier flags."""
    d = put(field(None, near=None), "hi")
    assert d.outcome is Outcome.ALLOW and "note:always_confirm.uncertain" in notes(d)
