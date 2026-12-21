"""F188 security fix H2: pay words and send words cover one shipped-locale list (hc.safety.ui_locales), and
that list cites Apple's documented macOS languages with the date it was checked."""

from hc.safety import pay_words, send_words, ui_locales
from hc.safety.ui_locales import SHIPPED_UI_LOCALES

# Apple's macOS UI languages other than English (ui_locales docstring); a change here must change both lists.
EXPECTED = {"ar", "ca", "cs", "da", "de", "el", "es", "fi", "fr", "he", "hi", "hr", "hu", "id", "it", "ja",
            "kk", "ko", "ms", "nb", "nl", "pl", "pt", "ro", "ru", "sk", "sl", "sv", "th", "tr", "uk", "vi",
            "zh-Hans", "zh-Hant"}  # fmt: skip


def test_the_shipped_list_is_the_documented_one() -> None:
    assert set(SHIPPED_UI_LOCALES) == EXPECTED and len(SHIPPED_UI_LOCALES) == len(EXPECTED)
    doc = ui_locales.__doc__ or ""
    assert "https://www.apple.com/macos/feature-availability/" in doc and "checked 2026-12-21" in doc


def test_pay_words_cover_exactly_the_shipped_locales() -> None:
    assert set(pay_words.PAY) == set(SHIPPED_UI_LOCALES)
    assert pay_words.WORDS.locales == frozenset(SHIPPED_UI_LOCALES)


def test_send_words_cover_english_and_exactly_the_shipped_locales() -> None:
    assert set(send_words.SEND) == {"en", *SHIPPED_UI_LOCALES}
    assert send_words.WORDS.locales == frozenset({"en", *SHIPPED_UI_LOCALES})


def test_every_locale_has_words() -> None:
    for table in (pay_words.PAY, send_words.SEND):
        assert all(len([w for w in text.split(",") if w.strip()]) >= 3 for text in table.values())
