"""F137 test step 2: case, spacing and look-alike variants confirm through the shared normaliser readings."""

import pytest

from hc.safety.gate import Outcome
from hc.safety.grant import field_hit
from unit.safety.grant_support import GRANT, PERMISSION, Resolver, button, gate, stage, tap

FREE_VARIANTS = [
    "ALLOW", "allow", "aLLoW",  # case
    "A l l o w", "A-l-l-o-w", "Al low", "A llow",  # spacing
    "Аllow", "Αllοw", "ＡＬＬＯＷ", "𝐀𝐥𝐥𝐨𝐰", "ᴬˡˡᵒʷ", "Rսn", "AlIow", "A11ow",  # look-alikes
    "Al​low", "Allow⁠", "Alloẃ",  # invisible and marks
    "AllowAccess", "ALLOWACCESS", "allowonce", "RunNow", "INSTALLNOW", "OpenAnyway", "OPENANYWAY",  # run-on
    "Always Allow", "Yes, I trust the authors", "I Agree", "Allow While Using App",  # prefixes
    "Learn how to allow pop-ups",  # long label: a context-free word anywhere asks (ADR 0025)
]  # fmt: skip
SHEET_VARIANTS = ["O K", "0K", "0pen", "OK", "Okay", "Continue", "Yes", "Enable", "Connect", "Pair",
                  "Add Extension", "Add to Chrome"]  # fmt: skip
NOT_GRANTS = ["Shallow", "Allowance", "Rerun", "Overrun", "Distrust", "Downloads", "Allowed", "Running",
              "Installed", "Trusted contacts", "Authorization status", "Shallow copy", "Rundown",
              "Don't Allow", "Don’t Allow", "Never Allow", "Do Not Trust", "Don't Open", "Block",
              "Next", "Done", "Save", "Cancel", "Not Now"]  # fmt: skip


@pytest.mark.parametrize("label", FREE_VARIANTS)
def test_context_free_variants_confirm_anywhere(label: str) -> None:
    _, rules, _ = stage(tap(), Resolver(e1=button(label)))
    assert GRANT in rules or PERMISSION in rules  # policy 2026-12-23: "open anyway" is a security override
    assert field_hit(label, context=False)


@pytest.mark.parametrize("label", SHEET_VARIANTS)
def test_context_variants_confirm_in_a_sheet_only(label: str) -> None:
    assert PERMISSION in stage(tap(), Resolver(e1=button(label, context="sheet")))[1]  # policy 2026-12-23
    assert GRANT not in stage(tap(), Resolver(e1=button(label)))[1]


FAMILIAR_IN_A_SHEET = ["Don't Allow", "Never Allow", "Do Not Trust", "Don't Open", "Block", "Next", "Done",
                       "Save", "Cancel", "Not Now"]  # fmt: skip


@pytest.mark.parametrize("label", NOT_GRANTS)
def test_pinned_non_grants_are_not_word_hits(label: str) -> None:
    assert field_hit(label, context=False) is None
    assert field_hit(label, context=True) is None
    _, rules, _ = stage(tap(), Resolver(e1=button(label)))
    assert GRANT not in rules, label


@pytest.mark.parametrize("label", FAMILIAR_IN_A_SHEET)
def test_familiar_non_grants_in_a_sheet_do_not_trip_unreadable(label: str) -> None:
    _, rules, _ = stage(tap(), Resolver(e1=button(label, context="sheet")))
    assert GRANT not in rules, label


def test_negation_exemption_is_exact() -> None:
    assert field_hit("Don't Allow, Allow", context=False)
    assert field_hit("Don't Allow Run", context=False)


@pytest.mark.parametrize("label", ["Allow" + "x" * 5000, "‮WOLLA"])
def test_oversized_and_bidi_fields_are_the_floors_job_and_still_must(label: str) -> None:
    _, rules, _ = stage(tap(), Resolver(e1=button(label)))
    assert GRANT not in rules
    d = gate(tap(), Resolver(e1=button(label)))
    assert d.outcome is Outcome.CONFIRM_MUST
    assert {"name_floor.oversized", "name_floor.unknown"} & set(d.rule_ids)
