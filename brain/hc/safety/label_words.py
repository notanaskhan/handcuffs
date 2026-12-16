"""Word lists for the permission-label stage (F040 security review). Hard-coded on purpose, like the floor.

Read over normalised text (core.match.normalise) split into ASCII letter/digit tokens.
- money(): a currency symbol (Unicode Sc), a currency code next to a number, a price (two decimals, or
  thousands separators: "1,299", "1.299,00", the Arabic separators U+066B/U+066C), any other symbol
  (Unicode Po/So except "." and ",") next to a digit ("💲50", "50%"), a field that is all digits, 3 or
  more ("499"), or a commit-to-pay word ("Place bid", "Book now", "Get", "Install", "1-Click").
- editing(): editing menu items (paste, cut, undo, redo, autofill, emoji & symbols, delete, clear, insert,
  transformations and case changes, substitutions, replace, bold, format).
- unfamiliar(): a word outside a small English UI allowlist. With sends or spends off the stage can't read
  it ("Envoyer", "Absenden"), so it fails closed. Known over-reach, accepted: harmless unlisted words deny
  too while those labels are off.
Known gaps: spelling-suggestion menu items (the suggested word itself replaces text, and it is any word)
are not editing() hits; generic button words (Continue, OK, Next, Done) can commit a purchase on the
next step and are not money() hits unless the control's label, item or value shows a price.
"""

import re
import unicodedata
from collections.abc import Iterable

SPEND_WORDS = frozenset({
    "bid", "bids", "book", "booking", "reserve", "reservation", "rent", "rental", "tip", "donate", "donation",
    "upgrade", "trial", "subscribe", "subscription", "purchase", "buy", "checkout", "order", "get", "install",
    "pay", "payment", "renew", "preorder", "pledge",
})  # fmt: skip
SPEND_PHRASES = ("1 click", "one click", "oneclick", "check out", "pre order")
EDIT_WORDS = frozenset({
    "paste", "cut", "undo", "redo", "autofill", "emoji", "delete", "clear", "insert", "transform",
    "transformations", "upper", "lower", "uppercase", "lowercase", "capitalize", "substitutions", "replace",
    "bold", "format",
})  # fmt: skip
CURRENCY_CODES = ("usd", "eur", "gbp", "jpy", "cny", "inr", "cad", "aud", "nzd", "chf", "sek", "nok", "dkk",
                  "pln", "czk", "huf", "brl", "mxn", "krw", "sgd", "hkd", "zar", "try", "rub", "aed", "btc",
                  "eth")  # fmt: skip
_CODES = "|".join(CURRENCY_CODES)
_CODE_NUMBER = re.compile(rf"(?<![a-z])(?:{_CODES})\s?\d|\d\s?(?:{_CODES})(?![a-z])")
_SEP = ".,\u066b\u066c"  # decimal and thousands separators, Latin and Arabic
_PRICE = re.compile(
    rf"(?<![\d{_SEP}])(?:\d{{1,3}}(?:[.,\u066c]\d{{3}})+(?:[.,\u066b]\d{{1,2}})?|\d{{1,9}}[.,\u066b]\d{{2}})(?![\d{_SEP}])"
)
_SYMBOLS = frozenset({"Po", "So"})
_SKIP = frozenset({"Zs", "Mn", "Me", "Cf"})  # spaces, variation selectors, joiners between symbol and digit
_TOKEN = re.compile(r"[a-z0-9]+")

_ENGLISH_UI_TEXT = """
a about above access account accounts action actions activity add address advanced after again album albums
alert alerts align all allow already also always and any app appearance apply apps archive archived are as
at attach attachment audio auto automatic back background backup bar before below block blocked body bold
bookmark bookmarks bottom box browse bug button by calendar call camera cancel caption card cards category
center change changes chat chats check choose clear click close closed code collapse color colour column
columns comment comments compose contact contacts content continue contrast copy create current custom dark
date day days default details dialog directory disable disabled discard display do document documents done
down download downloads draft drafts drop duplicate edit editor email enable enabled end enter event events
every exit expand export favorite favorites favourite favourites feedback file files filter find finish
first fit flag flagged folder folders font for format forward from front full general go grid group groups
help hidden hide history home horizontal hour hours icon icons image images import in inbox info information
insert inspector invite italic item items join junk keep keyboard label labels language large last later
layout learn left less library light line link links list lists load location lock log logout mail main
manage map mark media menu merge message messages minimize minute minutes mode month more move music mute my
name navigation new next no none normal not note notes notification notifications now of off ok okay on one
only open options or other out outbox output page pages panel password path pause people photo photos pin
play playlist plus post preferences preview previous print privacy profile properties publish quick quit
read recent recents record redo refresh reload remind reminder reminders rename repeat replace reply report
resend reset resize restore resume return review right rotate row rows run save saved scan screen search
second seconds section security see select selected selection send sent set settings setup share sheet show
shuffle side sidebar sign size skip small sort source spam spelling start status step stop storage style
subject submit summary support switch sync tab table tabs tag tags task tasks template text the theme this
thread time timer title to today toggle tool toolbar tools top trash try turn type underline unread up
update updates upload use user username users version vertical video view views volume week weeks welcome
what window windows with word wrap year yes you your zoom
"""
ENGLISH_UI = frozenset(_ENGLISH_UI_TEXT.split())


def tokens(normalised: str) -> list[str]:
    return _TOKEN.findall(normalised)


def _phrase(words: list[str], phrase: str) -> bool:
    return f" {phrase} " in f" {' '.join(words)} "


def _symbol_by_digit(text: str) -> bool:
    """A Po/So symbol (not "." or ",") right before or after a digit, spaces and joiners skipped."""
    chars = [c for c in text if unicodedata.category(c) not in _SKIP]
    for i, c in enumerate(chars):
        if unicodedata.category(c) not in _SYMBOLS or c in ".,":
            continue
        if (i > 0 and chars[i - 1].isdigit()) or (i + 1 < len(chars) and chars[i + 1].isdigit()):
            return True
    return False


def money(raw: Iterable[str], normalised: str) -> bool:
    fields = [*raw, normalised]
    if any(unicodedata.category(c) == "Sc" for text in fields for c in text):
        return True
    if _CODE_NUMBER.search(normalised) or any(_PRICE.search(text) for text in fields):
        return True
    if any(_symbol_by_digit(text) for text in fields):
        return True
    if any(len(f.strip()) >= 3 and f.strip().isdigit() for f in fields):
        return True  # a bare amount like "499"
    words = tokens(normalised)
    return any(w in SPEND_WORDS for w in words) or any(_phrase(words, p) for p in SPEND_PHRASES)


def editing(normalised: str) -> bool:
    return any(w in EDIT_WORDS for w in tokens(normalised))


def unfamiliar(normalised: str) -> bool:
    """A letters-only word the English UI allowlist doesn't hold (plural -s allowed)."""
    for word in tokens(normalised):
        if not word.isalpha() or word in ENGLISH_UI or word in SPEND_WORDS or word in EDIT_WORDS:
            continue
        if not (word.endswith("s") and word[:-1] in ENGLISH_UI):
            return True
    return False
