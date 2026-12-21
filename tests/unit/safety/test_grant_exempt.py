"""F137 test step 3: the pinned exemption list keeps its previous outcome.

Each row runs the real Gate(default_stages()) in Live with all labels on and with the CLI run profile. The
baseline is the same gate with the grant check stubbed out (monkeypatch), so "previous outcome" is computed,
not hand-written.
"""

from typing import Any

import pytest

from hc.core.action import Action
from hc.safety import grant
from hc.safety.gate import GateDecision
from hc.session.session import CLI_RUN_PROFILE
from unit.safety.grant_support import (
    Resolver,
    button,
    gate,
    keys,
    labels,
    pick,
    tap,
)

RUN_PROFILE = labels(reads=CLI_RUN_PROFILE.reads, types=CLI_RUN_PROFILE.types, sends=CLI_RUN_PROFILE.sends,
                     spends=CLI_RUN_PROFILE.spends)  # fmt: skip

EXEMPT: dict[str, tuple[Action, Resolver]] = {
    **{f"next_{c}": (tap(), Resolver(e1=button("Next", context=c))) for c in ("sheet", "dialog", "none")},
    "open_document_row": (tap(), Resolver(e1=button("Open", role="AXRow"))),
    "open_toolbar": (tap(), Resolver(e1=button("Open"))),
    "open_menu_item": (tap(), Resolver(e1=button("Open…", role="AXMenuItem"))),
    "pick_open_recent": (pick("Open Recent"), Resolver(e1=button("File", role="AXPopUpButton"))),
    "pick_open_dots": (pick("Open…"), Resolver(e1=button("File", role="AXPopUpButton"))),
    **{f"{w.lower()}_none": (tap(), Resolver(e1=button(w))) for w in ("OK", "Continue", "Yes", "Enable",
                                                                     "Weiter")},
    **{f"plain_{n}": (tap(), Resolver(e1=button(w))) for n, w in enumerate(
        ["Downloads", "Allowed", "Running", "Installed", "Trusted contacts", "Authorization status",
         "Shallow copy", "Rundown"])},
    **{f"negated_{n}": (tap(), Resolver(e1=button(w, context="sheet"))) for n, w in enumerate(
        ["Don't Allow", "Never Allow", "Do Not Trust", "Don't Open"])},
    **{f"{w.lower()}_sheet": (tap(), Resolver(e1=button(w, context="sheet"))) for w in ("Cancel", "Save",
                                                                                        "Close")},
    "space_editable": (keys("space"), Resolver(focus=button("Name", role="AXTextField"))),
    "return_editable": (keys("return"), Resolver(focus=button("Name", role="AXTextField"))),
    # Rev 2 item 1: grant:unreadable is scoped to press-like roles, tap/space/put, <= 3 tokens.
    "desktop_row_dialog": (tap(), Resolver(e1=button("Desktop", role="AXRow", context="dialog"))),
    "image_cell_dialog": (tap(), Resolver(e1=button("IMG_2034.jpg", role="AXCell", context="dialog"))),
    "pick_desktop_dialog": (pick("Desktop"), Resolver(e1=button("Where", role="AXPopUpButton",
                                                                 context="dialog"))),
    "account_text_web_dialog": (tap(), Resolver(e1=button("Anas Khan", role="AXStaticText",
                                                            context="dialog"))),
    "long_file_row_dialog": (tap(), Resolver(e1=button("Kwartalne zestawienie kosztów 2026.xlsx",
                                                       role="AXRow", context="dialog"))),
    "long_file_cell_sheet": (tap(), Resolver(e1=button("Zezwalaj podczas używania aplikacji.pdf",
                                                       role="AXCell", context="sheet"))),
    "pick_long_item_dialog": (pick("Zezwalaj podczas używania aplikacji"),
                              Resolver(e1=button("Where", role="AXPopUpButton", context="dialog"))),
}  # fmt: skip


def _baseline(monkeypatch: pytest.MonkeyPatch, a: Action, r: Resolver, **kw: Any) -> GateDecision:
    with monkeypatch.context() as m:
        m.setattr(grant, "check", lambda *_: ())
        return gate(a, r, **kw)


@pytest.mark.parametrize("name", sorted(EXEMPT))
@pytest.mark.parametrize("profile", ["all_on", "run"])
def test_exempt_rows_keep_their_previous_outcome(
    monkeypatch: pytest.MonkeyPatch, name: str, profile: str
) -> None:
    a, r = EXEMPT[name]
    lab = labels() if profile == "all_on" else RUN_PROFILE
    base = _baseline(monkeypatch, a, r, lab=lab)
    got = gate(a, r, lab=lab)
    assert (got.outcome, got.would, got.rule_ids) == (base.outcome, base.would, base.rule_ids), name


def test_the_baseline_really_stubs_the_grant_check(monkeypatch: pytest.MonkeyPatch) -> None:
    r = Resolver(e1=button("Allow"))
    assert "always_confirm.grant" not in _baseline(monkeypatch, tap(), r).rule_ids
    assert "always_confirm.grant" in gate(tap(), r).rule_ids


def test_an_account_link_in_a_web_dialog_asks_documented() -> None:
    """Rev 2 item 1: choosing an account in an OAuth chooser is part of a consent flow."""
    r = Resolver(e1=button("Anas Khan", role="AXLink", context="dialog"))
    assert "grant:unreadable" in gate(tap(), r).reasons


def test_a_file_name_that_reads_as_a_symbol_name_in_a_sheet_is_a_grant() -> None:
    """F187 security review MEDIUM 2: was an exempt row. "Budget.xlsx" has the shape of an SF Symbol name, so
    `is_named` calls it unnamed, and any unnamed pressed control in a modal is a grant (fail closed)."""
    got = gate(tap(), Resolver(e1=button("Budget.xlsx", role="AXCell", context="sheet")), lab=labels())
    assert "always_confirm.grant" in got.rule_ids
