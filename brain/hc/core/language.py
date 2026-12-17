"""The target app's UI language for the gate (F179 (b), ADR 0031).

The client reports the app's own resolved localization in every observation (`observation.app_language`,
protocol v1.2). The wire allows any short string without control characters; this is the one place that
decides what the gate may use: a BCP 47-like code (`de`, `en-GB`, `zh_Hant_TW`) of at most 35 characters.
Anything else (None, empty, whitespace, `Base`, a wrong type, too long) is None, and the gate treats None as
non-English: presses and typed text always ask (fail closed). The Mac's own preferred languages are never a
source: an app may run in another language than the Mac.
"""

import re

MAX_LENGTH = 35
_LANGUAGE = re.compile(r"[A-Za-z]{2,8}(?:[-_][A-Za-z0-9]{1,8}){0,4}")


def app_language(value: object) -> str | None:
    if type(value) is not str or len(value) > MAX_LENGTH or value.casefold() == "base":
        return None
    return value if _LANGUAGE.fullmatch(value) else None
