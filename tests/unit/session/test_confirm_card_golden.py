"""F138 test step 1: golden CLI cards. The `action:` line is the canonical rendering of the Action itself,
and the trusted lines come first. Every golden is a literal."""

import pytest

from hc.core.action import Verb
from hc.safety.tiers import Tier
from hc.session.confirm_fields import action_line
from hc.session.confirm_types import ConfirmRequest
from unit.session.card_support import card_request, shown_card

FOOT = "Approve? [y/N] (30 s, anything else cancels) "

PUT = card_request(Verb.PUT, "e7", "Message", ("always_confirm.newline", "name_floor.send"),
                   text="See you\nat 6", at="end")  # fmt: skip
PUT_CARD = "\n".join(
    [
        "── confirmation needed ─────────────────────",
        "action: put e7 at end (typed text below)",
        "why:    typed text has a line break (always_confirm.newline)",
        "why:    target is named Send (name_floor.send)",
        "agent:  Ada (agt_ada)",
        "app:    Notes (com.apple.Notes)",
        "target: Message",
        "text:",
        "│ See you",
        "│ at 6",
        "── Ada · Notes · Message · 2 lines · 12 chars",
        FOOT,
    ]
)

TAP = card_request(Verb.TAP, "e5", "Send", ("always_confirm.send", "name_floor.send"))
TAP_CARD = "\n".join(
    [
        "── confirmation needed ─────────────────────",
        "action: tap e5",
        "why:    sends (always_confirm.send)",
        "why:    target is named Send (name_floor.send)",
        "agent:  Ada (agt_ada)",
        "app:    Notes (com.apple.Notes)",
        "target: Send",
        "text:",
        "│ ",
        "── Ada · Notes · Send · 1 line · 0 chars",
        FOOT,
    ]
)

PICK = card_request(Verb.PICK, "e56", "Account", ("always_confirm.grant",), item="Delete all")
PICK_CARD = "\n".join(
    [
        "── confirmation needed ─────────────────────",
        "action: pick e56 (item below)",
        "why:    grants access or runs something (always_confirm.grant)",
        "agent:  Ada (agt_ada)",
        "app:    Notes (com.apple.Notes)",
        "target: Account",
        "text:",
        "│ Delete all",
        "── Ada · Notes · Account · 1 line · 10 chars",
        FOOT,
    ]
)

ERASE = card_request(Verb.KEYS, None, "", ("always_confirm.delete",), combo="cmd+backspace")
ERASE_CARD = "\n".join(
    [
        "── confirmation needed ─────────────────────",
        "action: keys cmd+backspace",
        "why:    deletes (always_confirm.delete)",
        "agent:  Ada (agt_ada)",
        "app:    Notes (com.apple.Notes)",
        "target: ",
        "text:",
        "│ ",
        "── Ada · Notes ·  · 1 line · 0 chars",
        FOOT,
    ]
)

RETURN = card_request(Verb.KEYS, None, "", ("always_confirm.send",), combo="return")
RETURN_CARD = "\n".join(
    [
        "── confirmation needed ─────────────────────",
        "action: keys return",
        "why:    sends (always_confirm.send)",
        "agent:  Ada (agt_ada)",
        "app:    Notes (com.apple.Notes)",
        "target: ",
        "text:",
        "│ ",
        "── Ada · Notes ·  · 1 line · 0 chars",
        FOOT,
    ]
)

REPLACE = card_request(Verb.PUT, "e7", "Title", ("risk.select_all_erase",), text="", at="replace")
REPLACE_CARD = "\n".join(
    [
        "── confirmation needed ─────────────────────",
        "action: put e7 replace (typed text below)",
        "why:    erases a selection (risk.select_all_erase)",
        "agent:  Ada (agt_ada)",
        "app:    Notes (com.apple.Notes)",
        "target: Title",
        "text:",
        "│ ",
        "── Ada · Notes · Title · 1 line · 0 chars",
        FOOT,
    ]
)

HEADS_UP = card_request(Verb.PUT, "e7", "Title", ("risk.reversible_change",), tier=Tier.HEADS_UP,
                        text="Draft", at="end")  # fmt: skip
HEADS_UP_CARD = "\n".join(
    [
        "── heads-up · goes ahead in 3 s ────────────",
        "action: put e7 at end (typed text below)",
        "why:    easy to undo (risk.reversible_change)",
        "agent:  Ada (agt_ada)",
        "app:    Notes (com.apple.Notes)",
        "target: Title",
        "text:",
        "│ Draft",
        "── Ada · Notes · Title · 1 line · 5 chars",
        "Enter = cancel · y+Enter = now · proceeds in 3 s ",
    ]
)

CASES = [
    (PUT, PUT_CARD, "put e7 at end (typed text below)"),
    (TAP, TAP_CARD, "tap e5"),
    (PICK, PICK_CARD, "pick e56 (item below)"),
    (ERASE, ERASE_CARD, "keys cmd+backspace"),
    (RETURN, RETURN_CARD, "keys return"),
    (REPLACE, REPLACE_CARD, "put e7 replace (typed text below)"),
    (HEADS_UP, HEADS_UP_CARD, "put e7 at end (typed text below)"),
]


@pytest.mark.parametrize(("request_", "card", "line"), CASES,
                         ids=["put", "tap", "pick", "keys-cmd-backspace", "keys-return", "put-replace",
                              "heads-up-put"])  # fmt: skip
def test_golden_card(request_: ConfirmRequest, card: str, line: str) -> None:
    shown = shown_card(request_)
    assert shown == card
    action = shown.splitlines()[1]
    assert action == "action: " + action_line(request_.action).render()
    assert action == "action: " + line
