"""Scrub provider error text before it goes anywhere (spec S-11: no secrets in errors, logs or crashes).

Linear time: the input is cut to SCAN_LEN before matching, and every pattern is bounded or anchored, so a
huge error body (an HTML error page) can't stall the event loop. Text is NFKC-folded, format characters
are removed and controls become spaces first, so they can't split a key and hide it from the patterns.
"""

import re
import unicodedata

MAX_LEN = 200
SCAN_LEN = 4096
_SECRETS = re.compile(
    r"(?i)(?:\b(?:sk|rk)\s*[-_]\s*[a-z0-9_\-]+|\baiza[a-z0-9_\-]+|\bxox[a-z]-[a-z0-9\-]+|\bgh[pousr]_[a-z0-9_]+"
    r"|\bbearer\s*\S+"
    r"|\b[A-Za-z0-9_\-]{0,24}?(?:x-goog-api-key|x-api-key|authorization|api[_-]?key|access[_-]?token|token|secret|password|passwd|pwd"
    r"|key)[\"']?\s*[:=]\s*[\"']?(?:(?:basic|bearer|token)\s+)?[^\s\"',}]+"
    r"|\b[a-z][a-z0-9+.\-]{0,30}://[^\s@]+@\S*|[A-Za-z0-9_\-]{32,})"
)
_TAIL = re.compile(r"\S*$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def _plain(text: str) -> str:
    """NFKC (full-width key prefixes become ASCII), then format characters (zero-width, bidi) removed."""
    folded = unicodedata.normalize("NFKC", text)
    return "".join(c for c in folded if c.isascii() or unicodedata.category(c) != "Cf")


def scrub(text: str) -> str:
    cut = text[:SCAN_LEN]
    if len(text) > SCAN_LEN:
        cut = _TAIL.sub("", cut)  # a token cut in half can't be recognised: drop the partial word
    spaced = _CONTROL.sub(" ", _plain(cut))  # before matching, so a control can't split a key
    cleaned = _SECRETS.sub("[redacted]", spaced).strip()
    return cleaned if len(cleaned) <= MAX_LEN else cleaned[: MAX_LEN - 1] + "…"
