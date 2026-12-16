"""Scrub provider error text before it goes anywhere (spec S-11: no secrets in errors, logs or crashes)."""

import re

MAX_LEN = 200
_SECRETS = re.compile(
    r"(?i)(?:sk-[a-z0-9_\-]+|aiza[a-z0-9_\-]+|bearer\s+\S+|x-api-key\s*[:=]\s*\S+|authorization\s*[:=]\s*\S+"
    r"|[a-z][a-z0-9+.\-]*://[^\s/@]+@\S*|[A-Za-z0-9_\-]{32,})"
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


def scrub(text: str) -> str:
    cleaned = _CONTROL.sub(" ", _SECRETS.sub("[redacted]", text)).strip()
    return cleaned if len(cleaned) <= MAX_LEN else cleaned[: MAX_LEN - 1] + "…"
