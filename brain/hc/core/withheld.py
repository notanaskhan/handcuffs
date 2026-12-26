"""Spoken secrets never reach a model (docs/engine/plan.md § 9): card numbers, one-time codes and passwords in
what the user said are replaced before any model call, on the partial and on the final text alike.

- a card number: a run of 13-19 digits (single spaces or dashes allowed between them) whose digits, or a
  stretch of whole groups inside it, pass the Luhn check and start with 2-6 (the card networks' first digit)
  -> CARD;
- a code: a run of 4-8 digits (3-8 after CVV / CVC / security code) right after a code word (code, OTP,
  one-time, verification, PIN, CVV, CVC, passcode, security code; up to three linking words between:
  "my code is", "the PIN number is") -> CODE; "zip / postal / area / country / promo code" is no code word;
- a password: the words after "password" / "passcode" / "passphrase" + "is / was / : / =" (also "type /
  enter / use / with [my] password X") up to the end of the clause, or a bare next word holding a digit or a
  symbol ("password hunter2") -> PASSWORD.

Phone numbers, dates, prices and order numbers without a code word stay as they are (no Luhn-valid card
shape, no trigger). Pure: no I/O, no logging. `scrub` is idempotent (the markers hold no digits).
Spoken digit words ("four one one one") are not read: the recognizer writes numbers as digits.
"""

import re
from typing import Final

CARD: Final = "[card number withheld]"
CODE: Final = "[code withheld]"
PASSWORD: Final = "[password withheld]"
MARKERS: Final = (CARD, CODE, PASSWORD)
REFUSAL: Final = "I won't type card numbers, codes or passwords; please enter it yourself."
NOTE: Final = (
    "Some of what the user said was withheld from you (shown as [card number withheld], [code withheld] or "
    "[password withheld]). Never type a withheld value or anything in its place; when the task needs it, "
    f'stop and tell the user: "{REFUSAL}"'
)

_DIGITS: Final = re.compile(r"(?<![\w.,/:])\d+(?:[ -]\d+)*(?![\w/]|[.,:]\d)")
_LINK: Final = r"(?:is|was|it's|its|my|the|number|no|code|reads|of|be|[:=#-])"
_CODE_WORDS: Final = (r"one[ -]?time(?:[ -]?(?:pass)?code)?|verification(?:[ -]code)?|security[ -]code|"
                      r"pass ?code|otp|pin|cvv2?|cvc2?|code")  # fmt: skip
_CODE: Final = re.compile(
    rf"(?<![\w-])(?<!zip )(?<!postal )(?<!post )(?<!area )(?<!country )(?<!promo )(?<!discount )"
    rf"(?<!coupon )(?<!voucher )(?<!gift )(?<!source )(?<!qr )(?<!bar )(?<!dial )(?<!order )(?<!product )"
    rf"(?<!tracking )(?<!booking )(?<!confirmation )(?<!reference )(?<!error )(?<!status )(?<!style )"
    rf"(?<!colour )(?<!color )(?<!tax )(?<!sort )(?<!swift )(?<!item )(?<!postcode )"
    rf"(?P<w>{_CODE_WORDS})\b(?:\W{{1,3}}{_LINK}(?!\w))*\W{{1,3}}(?P<d>\d(?:[ -]?\d){{2,7}})(?![\w]|[.,]\d)",
    re.IGNORECASE,
)
_SHORT_OK: Final = re.compile(r"cvv2?|cvc2?|security[ -]code", re.IGNORECASE)  # 3-digit codes
_END: Final = r"(?=\s*$|[,;!?]|\.(?:\s|$)|\s(?:and|then|into|in|on|for|to|so|please)\b)"
_PW_WORDS: Final = r"password|passcode|passphrase|pass word"
_PASSWORD: Final = re.compile(
    rf"(?<!\[)\b(?P<w>(?:{_PW_WORDS})(?:\s+(?:for|to|on|at)\s+\S+(?:\s+\S+)?)?(?:'s|\s+(?:is|was)\b|\s*[:=]))"
    rf"\s*(?P<s>\S.*?){_END}",
    re.IGNORECASE,
)
_NOT_SECRET: Final = (r"(?:field|box|settings?|page|manager|reset|screen|prompt|again|here|there|it|and|then|"
                      r"in|into|for|from|to|on|change|hint|strength|rules|requirements|form|link|button|"
                      r"is|was|please|now)\b")  # fmt: skip
_PASSWORD_VERB: Final = re.compile(
    rf"\b(?P<w>(?:type|enter|use|using|with|put|input|paste)\s+(?:in\s+)?(?:my\s+|the\s+|our\s+)?"
    rf"(?:{_PW_WORDS}))\s+(?!{_NOT_SECRET})(?P<s>\S.*?){_END}",
    re.IGNORECASE,
)

_PASSWORD_BARE: Final = re.compile(  # "password hunter2": a bare next word with a digit or a symbol in it
    rf"(?<!\[)\b(?P<w>{_PW_WORDS})\s+(?!{_NOT_SECRET})(?P<s>(?=\S*[^A-Za-z\s])[^\s\[]\S*)", re.IGNORECASE
)


def luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = ord(ch) - 48
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _card_shaped(digits: str) -> bool:
    return 13 <= len(digits) <= 19 and digits[0] in "23456" and luhn(digits)


def _is_card(run: str) -> bool:
    """The whole run, or a stretch of whole groups in it (a card read beside an expiry or a CVV)."""
    groups = re.split(r"[ -]", run)
    if _card_shaped("".join(groups)):
        return True
    if len(groups) == 1:
        return False
    for i in range(len(groups)):
        for j in range(i + 1, len(groups) + 1):
            if (i, j) != (0, len(groups)) and _card_shaped("".join(groups[i:j])):
                return True
    return False


def _cards(text: str) -> str:
    return _DIGITS.sub(lambda m: CARD if _is_card(m.group()) else m.group(), text)


def _code(m: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", m.group("d"))
    if len(digits) < 4 and _SHORT_OK.fullmatch(m.group("w")) is None:
        return m.group()
    start = m.start("d") - m.start()
    return m.group()[:start] + CODE


def _password(m: re.Match[str]) -> str:
    secret = m.group("s")
    if secret.strip() in MARKERS:
        return m.group()
    start = m.start("s") - m.start()
    return m.group()[:start] + PASSWORD


def scrub(text: str) -> str:
    """`text` with every spoken card number, code and password replaced by its marker."""
    if not isinstance(text, str) or not text:
        return text
    out = _cards(text)
    out = _CODE.sub(_code, out)
    out = _PASSWORD.sub(_password, out)
    out = _PASSWORD_VERB.sub(_password, out)
    return _PASSWORD_BARE.sub(_password, out)


def has(text: str) -> bool:
    """True when `scrub` would change `text` (or it already carries a marker)."""
    if not isinstance(text, str) or not text:
        return False
    return scrub(text) != text or any(m in text for m in MARKERS)
