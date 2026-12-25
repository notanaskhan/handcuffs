"""F188 step 1 (contract D1, D2, Rev 1 items 1-3, 5, Rev 2 items 2, 3, 5, 7): with Spends on, a money press
is one tap (`always_confirm.spend`), in every UI language, through the real default gate; value and near
text on a named control count only for strong signals, so ordinary values just run."""

from collections.abc import Callable

import pytest

from hc.core.action import Verb
from hc.safety.gate import GateDecision, Outcome
from hc.safety.intent import TargetInfo
from unit.safety.smooth_support import View, act, button, field, judge, keys, notes, put, tap

SPEND, UNKNOWN_FLOOR = "always_confirm.spend", "name_floor.unknown"
MUST, ALLOW = Outcome.CONFIRM_MUST, Outcome.ALLOW


def pick(item: str, label: str = "Actions") -> GateDecision:
    return judge(act(Verb.PICK, item=item), View(e1=button(label, role="AXPopUpButton")))


TAPS: dict[str, Callable[[], GateDecision]] = {
    "kaufen euro de": lambda: tap(button("Kaufen 4,99 €"), ui="de"),
    "continue value price": lambda: tap(button("Continue", value="$4.99")),
    "unnamed get near price": lambda: tap(button(None, near="Get $4.99")),
    "space thousands kr": lambda: tap(button("1 299 kr")),
    "no-break space thousands": lambda: tap(button("1 299")),
    "narrow no-break space": lambda: tap(button("1 299,00")),
    "apostrophe thousands": lambda: tap(button("CHF 1'299")),
    "yen": lambda: tap(button("¥1,200")),
    "usd code": lambda: tap(button("USD 10")),
    "kr before number": lambda: tap(button("kr 99")),
    "sar code": lambda: tap(button("SAR 50")),
    "rent": lambda: tap(button("Rent")),
    "tip": lambda: tap(button("Tip")),
    "bid": lambda: tap(button("Bid")),
    "kaufen word only de": lambda: tap(button("Kaufen"), ui="de"),
    "bezahlen": lambda: tap(button("Jetzt bezahlen"), ui="de"),
    "comprar es": lambda: tap(button("Comprar"), ui="es"),
    "acheter fr": lambda: tap(button("Acheter"), ui="fr"),
    "kop sv": lambda: tap(button("Köp"), ui="sv"),
    "kupit ru": lambda: tap(button("Купить"), ui="ru"),
    "konyu ja": lambda: tap(button("購入する"), ui="ja"),
    "goumai zh": lambda: tap(button("立即购买"), ui="zh-Hans"),
    "gyeolje ko": lambda: tap(button("결제"), ui="ko"),
    "named continue near price": lambda: tap(button("Continue", near="Total $4.99")),
    "pick priced item": lambda: pick("$4.99 / month"),
    "keys space on priced button": lambda: keys("space", button("$4.99")),
    "keys shift+space on priced button": lambda: keys("shift+space", button("$4.99")),
    "put into priced button": lambda: put(button("Continue", value="€4,99"), " "),
    "yen ideograph": lambda: tap(button("500円")),
    "yuan ideograph": lambda: tap(button("300元")),
    "rouble abbreviation": lambda: tap(button("99 руб.")),
    "rouble r dot": lambda: tap(button("Итого 99 р.")),
    "won": lambda: tap(button("9,900원 결제"), ui="ko"),
    "hryvnia": lambda: tap(button("199 грн")),
    "zloty": lambda: tap(button("49,99 zł")),
    "koruna": lambda: tap(button("199 Kč")),
    "swiss franc dot": lambda: tap(button("Fr. 12")),
    "riyal": lambda: tap(button("50 ريال"), ui="ar"),
    "riyal abbreviation": lambda: tap(button("ر.س 50"), ui="ar"),
    "dirham": lambda: tap(button("100 درهم"), ui="ar"),
    "value strong price": lambda: tap(button("Continue", value="1 299,00 kr")),
    "value code": lambda: tap(button("Continue", value="EUR 12")),
}


@pytest.mark.parametrize("name", list(TAPS))
def test_money_presses_tap_spend(name: str) -> None:
    d = TAPS[name]()
    assert d.outcome is MUST, (name, d)
    assert SPEND in d.rule_ids, (name, d.rule_ids)
    assert "money:press" in d.reasons, (name, d.reasons)


@pytest.mark.parametrize("ui", ["en", "de", None])
def test_continue_with_no_money_just_runs(ui: str | None) -> None:
    d = tap(button("Continue"), ui=ui)
    assert (d.outcome, d.rule_ids) == (ALLOW, ())


def test_weiter_in_german_just_runs_with_a_note() -> None:
    """Rev 1 item 2: the residual (a non-English word outside the pay list) just runs, with its note."""
    d = tap(button("Weiter"), ui="de")
    assert (d.outcome, d.rule_ids) == (ALLOW, ())
    assert "note:always_confirm.non_english_ui" in notes(d)


JUST_RUNS: dict[str, Callable[[], GateDecision]] = {
    "zoom popup 100%": lambda: tap(button("Zoom", role="AXPopUpButton", value="100%")),
    "font size popup 120": lambda: tap(button("Font size", role="AXPopUpButton", value="120")),
    "slider 250": lambda: tap(button("Volume", role="AXSlider", value="250")),
    "checkbox 1": lambda: tap(button("Show ruler", role="AXCheckBox", value="1")),
    "named near bare number": lambda: tap(button("Continue", near="Ref 4815")),
    "named near percent": lambda: tap(button("Continue", near="Battery 80%")),
    "value pay word": lambda: tap(button("Continue", value="Kaufen")),
    "space on a zoom popup": lambda: keys("space", button("Zoom", role="AXPopUpButton", value="100%")),
}


@pytest.mark.parametrize("name", list(JUST_RUNS))
def test_ordinary_values_and_named_near_text_just_run(name: str) -> None:
    """Rev 2 item 3 (smooth by default): value and named near text count only for strong signals."""
    d = JUST_RUNS[name]()
    assert (d.outcome, d.rule_ids) == (ALLOW, ()), (name, d)


CLASSIFIER_KEYWORDS: dict[str, Callable[[], GateDecision]] = {
    "value buy word": lambda: tap(button("Continue", value="Buy")),
}


@pytest.mark.parametrize("near, value", [("Sort order", None), (None, "Sort order")])
def test_a_select_named_by_an_order_word_just_runs(near: str | None, value: str | None) -> None:
    """Human 2026-12-26: a tap on a pop-up (a select) opens it, it doesn't spend (hc.safety.entry), so the
    classifier's spend stems no longer read its label, near text or value (the old over-reach residual)."""
    d = tap(button("Sort by", role="AXPopUpButton", near=near, value=value))
    assert (d.outcome, d.rule_ids) == (ALLOW, ()), d


@pytest.mark.parametrize("name", list(CLASSIFIER_KEYWORDS))
def test_words_in_value_or_named_near_add_no_money_press(name: str) -> None:
    """Rev 2 item 3: spend.check skips SPEND_WORDS in the value and named near text. These rows still tap,
    as before F188: the classifier's own keyword reading (intent `keyword:spend:*`) reads label, near and
    value; F188 neither widens nor narrows it (ADR 0055 over-reach residual: order, book, upgrade...)."""
    d = CLASSIFIER_KEYWORDS[name]()
    assert d.rule_ids == ("always_confirm.spend",) and "money:press" not in d.reasons, (name, d)
    assert any(r.startswith("keyword:spend:") for r in d.reasons)


def test_return_on_a_priced_default_button_adds_spend() -> None:
    """Rev 2 item 5: Return presses the focused default button; a price on it is a spend beside the send."""
    d = keys("return", button("Buy $4.99", window_default_button=True))
    assert d.outcome is MUST and {"always_confirm.send", SPEND} <= set(d.rule_ids), d
    assert "money:press" in d.reasons


def test_return_in_a_field_reads_no_money() -> None:
    d = keys("return", field("Message", value="$4.99"))
    assert d.rule_ids == ("always_confirm.send",), d


def test_typing_a_price_into_a_text_field_is_not_a_press() -> None:
    d = put(field("Amount"), "4.99")
    assert SPEND not in d.rule_ids


class OnceThenRaises:
    """Answers the first resolve (the classifier's), then fails: spend's own read must fail closed."""

    def __init__(self, target: TargetInfo) -> None:
        self.target, self.calls = target, 0

    def resolve(self, ref: str) -> TargetInfo | None:
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("resolver went away")
        return self.target

    def focused(self) -> TargetInfo | None:
        return None

    def grant_view(self) -> bool:
        return False


def test_a_second_read_that_fails_is_unreadable() -> None:
    from hc.safety import spend
    from unit.safety.smooth_support import context

    resolver = OnceThenRaises(button("Continue", value="$4.99"))
    ctx = context(resolver)
    assert spend.check(act(Verb.TAP), ctx) == ("money:press",)  # the first read answers
    assert spend.check(act(Verb.TAP), ctx) == ("money:unreadable",)  # the second raises


def test_the_stage_turns_unreadable_into_the_floor_tap(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.safety import spend
    from hc.safety.stages import AlwaysConfirmStage
    from unit.safety.smooth_support import context

    monkeypatch.setattr(spend, "check", lambda action, ctx: ("money:unreadable",))
    result = AlwaysConfirmStage()(act(Verb.TAP), context(View(e1=button("Continue"))))
    assert result.outcome is MUST and UNKNOWN_FLOOR in result.rule_ids, result
    assert "money:unreadable" in result.reasons


def test_malformed_target_is_unreadable() -> None:
    from hc.safety import spend
    from unit.safety.smooth_support import context

    ctx = context(View(e1="not a target"))  # type: ignore[arg-type]
    assert spend.check(act(Verb.TAP), ctx) == ("money:unreadable",)


def test_press_fields_read_value_and_near() -> None:
    """Rev 1 item 3: the label stage reads money in near text on a named control too, and in the value."""
    from hc.safety import spend

    fields = spend.press_fields(button("Continue", near="Total $4.99", value="x"), "")
    assert "Total $4.99" in fields and "Continue" in fields and "x" in fields
    assert spend.money_press(button("Continue", near="Total $4.99"), "")
    assert spend.money_press(button("Continue", value="499"), "")  # the wide reading: a bare amount
    assert not spend.money_press(button("Continue", near="Next step"), "")


def test_spend_press_reads_value_and_named_near_strong_only() -> None:
    from hc.safety import spend

    assert spend.spend_press(button("Continue", value="$4.99"), "")
    assert not spend.spend_press(button("Continue", value="499"), "")
    assert not spend.spend_press(button("Continue", value="50%"), "")
    assert not spend.spend_press(button("Continue", near="Buy now"), "")
    assert spend.spend_press(button(None, near="Buy now"), "")  # unnamed: near is its name, read in full
    assert spend.spend_press(button("Buy"), "")


class SecondReadFails:
    """The gate's earlier stages read the target; spend's own read (hc.safety.pressed, F188 fix) fails."""

    def __init__(self, target: TargetInfo) -> None:
        self.target = target

    def resolve(self, ref: str) -> TargetInfo | None:
        import inspect

        if any(f.filename.endswith(("spend.py", "pressed.py")) for f in inspect.stack()[1:4]):
            raise RuntimeError("resolver went away")
        return self.target

    def focused(self) -> TargetInfo | None:
        return None

    def grant_view(self) -> bool:
        return False


def test_an_unreadable_second_read_taps_through_the_gate() -> None:
    """Mutant M-d: spend's own failed read is one tap (`name_floor.unknown`), never a just-runs."""
    from unit.safety.smooth_support import judge

    d = judge(act(Verb.TAP), SecondReadFails(button("Continue")))
    assert d.outcome is MUST and UNKNOWN_FLOOR in d.rule_ids, d
    assert "money:unreadable" in d.reasons
