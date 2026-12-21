"""F188 Rev 2 items 3 and 4: the one-way invariant (every money:press tap with Spends on is a `label.spends`
or `label.unknown` deny with Spends off), property-tested over seeded random presses, and the pre-F188
Spends-off corpus: every deny it recorded is still a deny (Spends-off denies only ever get wider)."""

import json
import random
from pathlib import Path

import pytest

from hc.core.action import Verb
from hc.safety.gate import Outcome
from unit.safety.smooth_support import View, act, all_on, button, judge
from unit.safety.spend_corpus import cases, spends_off

CORPUS = Path(__file__).with_name("spends_off_corpus.json")
PIECES = ["Continue", "Buy", "Kaufen", "$4.99", "4,99 €", "499", "1 299", "1'299", "kr", "USD", "10", "50%",
          "Order", "Sort", "Open", "Weiter", "Commander", "注文", "Купить", "500円", "99 руб.", "ريال", "Get",
          "Info", "Total", "Next", "Fr. 12", "zł", "1.5", "Book", "Rent", "Tip", "Done", "OK", "Button", "",
          " ", " ", "Bezahlen", "Pedido", "100", "1", "2024", "Stake", "Claim", "Convert"]  # fmt: skip
ROLES = ["AXButton", "AXPopUpButton", "AXCheckBox", "AXSlider", "AXLink", "AXMenuItem"]
UIS = ["en", "de", "ja", None]
DENIES = {"label.spends", "label.unknown"}


def _text(rng: random.Random) -> str | None:
    if rng.random() < 0.25:
        return None
    return " ".join(rng.choice(PIECES) for _ in range(rng.randint(1, 3))).strip() or None


def _press(rng: random.Random) -> tuple[object, View]:
    control = button(_text(rng), role=rng.choice(ROLES), value=_text(rng), near=_text(rng))
    how = rng.choice(["tap", "pick", "space", "return", "put"])
    if how == "tap":
        return act(Verb.TAP), View(e1=control)
    if how == "pick":
        return act(Verb.PICK, item=_text(rng) or "Item"), View(e1=control)
    if how == "put":
        return act(Verb.PUT, text=" "), View(e1=control)
    return act(Verb.KEYS, None, combo=how), View(control)


@pytest.mark.parametrize("seed", range(8))
def test_every_spend_tap_is_a_spends_off_deny(seed: int) -> None:
    rng = random.Random(seed)
    taps = 0
    for _ in range(150):
        action, view = _press(rng)
        ui = rng.choice(UIS)
        on = judge(action, view, ui=ui)  # type: ignore[arg-type]
        if "money:press" not in on.reasons:
            continue
        taps += 1
        assert "always_confirm.spend" in on.rule_ids, on
        off = judge(action, view, ui=ui, labels=all_on(spends=False))  # type: ignore[arg-type]
        assert off.outcome is Outcome.DENY and DENIES & set(off.rule_ids), (action, view.__dict__, ui, off)
    assert taps > 0  # the generator does reach money presses


def test_the_pre_f188_spends_off_corpus_still_denies() -> None:
    recorded = json.loads(CORPUS.read_text(encoding="utf-8"))
    not_denied = set(recorded["not_denied"])
    built = list(cases())
    assert len(built) == recorded["cases"]  # the builder is unchanged
    for case_id, action, view, ui in built:
        if case_id in not_denied:
            continue
        result = spends_off(action, view, ui)
        assert result.outcome is Outcome.DENY, (case_id, result)


SEND_PIECES = ["Envoyer", "Send", "Reply", "Antworten", "Отправить", "送信", "paperplane.fill", "Weiter",
               "Open", "Kirim", "Gửi", "Respond", "Comment", "Sent", "Отправленные", "Button", "", "Share",
               "إرسال", "提交", "Soumettre", "Ответ", "Отпр-авить", "送·信", "arrow.up",
               "square.and.arrow.up", "הגש", "जमा करें"]  # fmt: skip


@pytest.mark.parametrize("seed", range(6))
def test_every_send_word_tap_is_a_sends_off_deny(seed: int) -> None:
    """F188 security fix H1: the same one-way invariant for `send:press` and Sends off."""
    rng = random.Random(1000 + seed)
    taps = 0
    for _ in range(120):
        label = " ".join(rng.choice(SEND_PIECES) for _ in range(rng.randint(1, 2))).strip() or None
        near = rng.choice([None, *SEND_PIECES])
        control = button(label, role=rng.choice(ROLES), near=near)
        how = rng.choice(["tap", "space", "return", "put", "pick"])
        if how == "tap":
            action, view = act(Verb.TAP), View(e1=control)
        elif how == "pick":
            action, view = act(Verb.PICK, item=rng.choice(SEND_PIECES) or "Item"), View(e1=control)
        elif how == "put":
            action, view = act(Verb.PUT, text=" "), View(e1=control)
        else:
            action, view = act(Verb.KEYS, None, combo=how), View(control)
        ui = rng.choice(UIS)
        on = judge(action, view, ui=ui)
        if "send:press" not in on.reasons:
            continue
        taps += 1
        assert "always_confirm.send" in on.rule_ids, on
        off = judge(action, view, ui=ui, labels=all_on(sends=False))
        assert off.outcome is Outcome.DENY and {"label.sends", "label.unknown"} & set(off.rule_ids), off
    assert taps > 0
