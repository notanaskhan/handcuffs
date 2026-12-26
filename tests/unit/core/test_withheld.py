"""Spoken card numbers, codes and passwords never reach a model (plan.md § 9; seam review HIGH 1)."""

import pytest

from hc.core import withheld
from hc.core.withheld import CARD, CODE, PASSWORD, has, luhn, scrub


@pytest.mark.parametrize(
    ("said", "want"),
    [
        ("pay with 4111 1111 1111 1111", f"pay with {CARD}"),
        ("card 4111-1111-1111-1111", f"card {CARD}"),
        ("4111111111111111", CARD),
        ("use 5555555555554444 please", f"use {CARD} please"),
        ("amex 378282246310005", f"amex {CARD}"),
        ("4111 1111 1111 1111 123", CARD),  # read with the CVV after it
        ("pay with 4111 1111 1111 1111 exp 12/27", f"pay with {CARD} exp 12/27"),
    ],
)
def test_card_numbers(said: str, want: str) -> None:
    assert scrub(said) == want
    assert has(said)


@pytest.mark.parametrize(
    ("said", "want"),
    [
        ("my code is 482917", f"my code is {CODE}"),
        ("the verification code is 4 8 2 9 1 7", f"the verification code is {CODE}"),
        ("enter the OTP 123-456", f"enter the OTP {CODE}"),
        ("one-time code: 90210", f"one-time code: {CODE}"),
        ("PIN 1234", f"PIN {CODE}"),
        ("my pin number is 4321", f"my pin number is {CODE}"),
        ("cvv is 123", f"cvv is {CODE}"),
        ("the CVC 9876", f"the CVC {CODE}"),
        ("security code 321", f"security code {CODE}"),
        ("passcode is 1234", f"passcode is {CODE}"),
    ],
)
def test_codes(said: str, want: str) -> None:
    assert scrub(said) == want


@pytest.mark.parametrize(
    ("said", "want"),
    [
        ("my password is hunter2", f"my password is {PASSWORD}"),
        ("my password is correct horse battery staple, then click login",
         f"my password is {PASSWORD}, then click login"),
        ("log in with password hunter2 and click submit",
         f"log in with password {PASSWORD} and click submit"),
        ("type my password Tr0ub4dor", f"type my password {PASSWORD}"),
        ("password: p@ss w0rd", f"password: {PASSWORD}"),
        ("password hunter2", f"password {PASSWORD}"),
        ("the password for gmail is Tr0ub4dor. Then sign in",
         f"the password for gmail is {PASSWORD}. Then sign in"),
    ],
)  # fmt: skip
def test_passwords(said: str, want: str) -> None:
    assert scrub(said) == want


@pytest.mark.parametrize(
    "said",
    [
        "call 415 555 0132",
        "call +1 (415) 555-0132",
        "text 0044 20 7946 0958",
        "book it on 2026-12-26 at 3pm",
        "the 12/25/2026 flight",
        "the one for $1,299.99",
        "it costs 1499 dollars",
        "order number 1234567890123",
        "track order 4111111111111112",
        "the order code 12345",
        "zip code 94110",
        "area code 415",
        "promo code SAVE20 then 2025",
        "open password settings",
        "change my password",
        "what's the password?",
        "enter the password in the field",
        "click Continue",
        "the first option",
        "play song 2",
        "set the timer for 1500 seconds",
        "flight UA 1234 on 3 January 1990",
    ],
)
def test_no_false_positives(said: str) -> None:
    assert scrub(said) == said
    assert not has(said)


def test_idempotent_and_marker_counts() -> None:
    said = "card 4111 1111 1111 1111, code 123456 and password is hunter2"
    once = scrub(said)
    assert scrub(once) == once
    assert "4111" not in once and "123456" not in once and "hunter2" not in once
    assert has(once)  # a marker already there still counts


def test_luhn() -> None:
    assert luhn("4111111111111111")
    assert not luhn("4111111111111112")


def test_odd_input() -> None:
    assert scrub("") == ""
    assert not has("")
    assert withheld.REFUSAL in withheld.NOTE
