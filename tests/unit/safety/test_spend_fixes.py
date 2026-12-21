"""F188 security fixes H2 (pay words for every shipped locale), M1 (money moves that aren't purchases) and
M2 (look-alike and padded spellings): each taps through the real default gate with labels all on."""

import pytest

from hc.core.match import normalise
from hc.safety.gate import Outcome
from hc.safety.label_words import money
from hc.safety.locale_words import mixed_script, script_fold
from unit.safety.smooth_support import button, tap

SPEND, UNKNOWN = "always_confirm.spend", "name_floor.unknown"

# The security review's H2 examples, each in its locale's UI.
H2 = [("id", "Beli sekarang"), ("vi", "Mua ngay"), ("th", "ซื้อเลย"), ("he", "קנה עכשיו"), ("el", "Αγορά"),
      ("hi", "अभी खरीदें"), ("hu", "Megrendelés"), ("ro", "Cumpără acum"), ("sk", "Kúpiť"), ("hr", "Kupi sada"),
      ("ms", "Beli"), ("kk", "Сатып алу")]  # fmt: skip


@pytest.mark.parametrize(("locale", "label"), H2, ids=[loc for loc, _ in H2])
def test_the_review_pay_words_tap_spend(locale: str, label: str) -> None:
    for ui in (locale, "en"):
        d = tap(button(label), ui=ui)
        assert d.outcome is Outcome.CONFIRM_MUST and SPEND in d.rule_ids, (ui, label, d)
        assert "money:press" in d.reasons


M1 = ["Deposit", "Withdraw", "Transfer", "Sell", "Trade", "Place trade", "Bet", "Place bet", "Wager", "Swap",
      "Add funds", "Top up", "Cash out", "Redeem", "Join Premium", "Upgrade to Premium", "Make offer",
      "Enroll", "Withdraw $50", "Swap tokens", "Invest", "Stake", "Staking", "Exchange", "Convert", "Mint",
      "Claim", "Bridge", "Stake ETH", "Claim rewards"]  # fmt: skip


@pytest.mark.parametrize("label", M1)
def test_money_moves_tap_spend(label: str) -> None:
    assert money([label], normalise(label)), label
    d = tap(button(label, context="none"))
    assert d.outcome is Outcome.CONFIRM_MUST and SPEND in d.rule_ids, (label, d)


M2 = {
    "tatweel": ("ar", "شـراء", SPEND),
    "cyrillic with a latin a": ("ru", "Оплaтить", UNKNOWN),
    "order with latin k and a": ("ru", "Оформить заkaз", UNKNOWN),
    "space inside han": ("ja", "購 入", SPEND),
    "latin with a cyrillic a": ("en", "Purchаse", UNKNOWN),
    "greek omicron in latin": ("en", "Ordεr", UNKNOWN),
}


@pytest.mark.parametrize("row", list(M2))
def test_padded_and_mixed_spellings_tap(row: str) -> None:
    locale, label, rule = M2[row]
    d = tap(button(label, context="none"), ui=locale)
    assert d.outcome is Outcome.CONFIRM_MUST and rule in d.rule_ids, (row, d)
    if rule == UNKNOWN:
        assert {"money:unreadable", "script:mixed"} <= set(d.reasons)


def test_script_fold_drops_tatweel_and_spaces_inside_scripts_only() -> None:
    assert script_fold("شـراء") == script_fold("شراء")
    assert script_fold("購 入") == "購入"
    assert script_fold("Оформить заказ") == "оформитьзаказ"
    assert script_fold("Buy now") == "buy now"  # Latin spaces stay
    assert script_fold("ซื้อ") != script_fold("ซอ")  # Thai marks are letters: kept
    assert script_fold("ख़रीदें") == script_fold("खरीदें")  # the nukta is dropped
    # re-check: dashes, connectors, periods and middle dots inside a non-Latin run are dropped too
    for padded, plain in (
        ("Отпр-авить", "отправить"),
        ("送·信", "送信"),
        ("إ-رسال", "ارسال"),
        ("Отпр.авить", "отправить"),
        ("送_信", "送信"),
        ("送・信", "送信"),
    ):
        assert script_fold(padded) == plain, padded
    assert script_fold("Wi-Fi сеть") == "wi-fi сеть"  # Latin punctuation and a Latin/other boundary stay
    assert script_fold("Mac-адрес") == "mac-адрес"


@pytest.mark.parametrize("text", ["Оплaтить", "заkaз", "Purchаse", "Ordεr", "Pа\u200by"])
def test_mixed_script_words(text: str) -> None:
    assert mixed_script(text), text


READABLE = ["Оплатить", "Buy now", "Wi-Fi сеть", "Mac-адрес", "注文を確定する", "iPhone購入", "MacBook Pro",
            "Αγορά", "Kúpiť", "", "1 299 ₽", "ΑΒΓ ABC"]  # fmt: skip


@pytest.mark.parametrize("text", READABLE)
def test_single_script_words_are_readable(text: str) -> None:
    assert not mixed_script(text), text


def test_a_mixed_word_on_an_ordinary_named_value_adds_no_card() -> None:
    """Only the name is read for mixed scripts (label, item, unnamed near), never a value."""
    d = tap(button("Zoom", role="AXPopUpButton", value="Оплaтить", context="none"))
    assert (d.outcome, d.rule_ids) == (Outcome.ALLOW, ()), d
