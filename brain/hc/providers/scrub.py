"""Scrub provider error text before it goes anywhere (spec S-11: no secrets in errors, logs or crashes).

Linear time: the input is cut to SCAN_LEN before matching, and every pattern is bounded or anchored, so a
huge error body (an HTML error page) can't stall the event loop. Format characters (zero-width, bidi) are
removed first so they can't split a key and hide it from the patterns.
"""

import re
import unicodedata

MAX_LEN = 200
SCAN_LEN = 4096
_SECRETS = re.compile(
    r"(?i)(?:sk-[a-z0-9_\-]+|aiza[a-z0-9_\-]+|bearer\s+\S+|x-api-key\s*[:=]\s*\S+|authorization\s*[:=]\s*\S+"
    r"|(?:api[_-]?key|access[_-]?token|token|secret|password|passwd|pwd)\s*[:=]\s*\S+"
    r"|\b[a-z][a-z0-9+.\-]{0,30}://[^\s@]+@\S*|[A-Za-z0-9_\-]{32,})"
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def _drop_format(text: str) -> str:
    return "".join(c for c in text if c.isascii() or unicodedata.category(c) != "Cf")


def scrub(text: str) -> str:
    cut = _drop_format(text[:SCAN_LEN])
    cleaned = _CONTROL.sub(" ", _SECRETS.sub("[redacted]", cut)).strip()
    return cleaned if len(cleaned) <= MAX_LEN else cleaned[: MAX_LEN - 1] + "…"
