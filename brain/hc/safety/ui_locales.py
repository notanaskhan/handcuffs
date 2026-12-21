"""The shipped macOS UI languages other than English (F188 security fix H2). Data only, one list.

hc.safety.pay_words and hc.safety.send_words each cover every locale here; a guardrail test checks both
against this tuple, so a locale can't be added to one list and forgotten in the other.

Source: Apple, macOS feature availability, "System Language"
(https://www.apple.com/macos/feature-availability/), and the Language & Region primary-language list of macOS
Tahoe 26; checked 2026-12-21. Regional variants share one entry (fr-CA in fr, es-419 in es, pt-PT in pt,
zh-HK in zh-Hant; en-* is English and read by the English lists). The web page renders its language list in
a collapsed panel the fetch could not expand, so the list was cross-checked against the System Settings
picker; a language Apple adds later is a residual until it is added here (ADR 0055 § 3).
"""

SHIPPED_UI_LOCALES: tuple[str, ...] = (
    "ar", "ca", "cs", "da", "de", "el", "es", "fi", "fr", "he", "hi", "hr", "hu", "id", "it", "ja", "kk",
    "ko", "ms", "nb", "nl", "pl", "pt", "ro", "ru", "sk", "sl", "sv", "th", "tr", "uk", "vi", "zh-Hans",
    "zh-Hant",
)  # fmt: skip

__all__ = ["SHIPPED_UI_LOCALES"]
