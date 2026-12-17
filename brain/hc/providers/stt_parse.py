"""Strict parsing of a transcription response body (F095 section 2, ADR 0019). Pure.

The body must be UTF-8 JSON: an object whose `text` is a string. Duplicate keys, NaN/Infinity, numbers too
long to convert and nesting too deep to decode are refused. Every other key (`usage`, `logprobs`,
`languages`, `language`, `duration`, `segments`) is ignored and never read. The text is untrusted (spec
S-10) and is normalised: control characters and line/paragraph separators become a space, format characters
(bidi controls, zero-width) and lone surrogates are removed, whitespace runs collapse to one space and the
ends are trimmed. At most MAX_TEXT code points (the wire's `transcript.text`); longer is an error, never cut.
Errors are fixed messages raised outside any handler: never a byte of the body.
"""

import json
import unicodedata
from typing import Any

from hc.providers.base import ProviderError

__all__ = [
    "MALFORMED",
    "MAX_RESPONSE_BYTES",
    "MAX_TEXT",
    "SHAPE",
    "TOO_LONG",
    "normalise",
    "parse_transcript",
]

MAX_RESPONSE_BYTES = 65_536
MAX_TEXT = 4000
MALFORMED = "malformed JSON in response"
SHAPE = "unexpected response shape"
TOO_LONG = "transcript too long"
_SPACE_CATEGORIES = frozenset({"Cc", "Zl", "Zp"})
_DROP_CATEGORIES = frozenset({"Cf", "Cs"})


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def _constant(_name: str) -> Any:
    raise ValueError("non-finite number")


def parse_transcript(body: bytes) -> str:
    obj: Any = None
    bad = False
    try:
        obj = json.loads(body.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
    except ValueError, RecursionError:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        bad = True
    if bad:
        raise ProviderError(MALFORMED)
    text = obj.get("text") if isinstance(obj, dict) else None
    if type(text) is not str:
        raise ProviderError(SHAPE)
    out = normalise(text)
    if len(out) > MAX_TEXT:
        raise ProviderError(TOO_LONG)
    return out


def normalise(text: str) -> str:
    kept = []
    for char in text:
        category = unicodedata.category(char)
        if category in _SPACE_CATEGORIES:
            kept.append(" ")
        elif category not in _DROP_CATEGORIES:
            kept.append(char)
    return " ".join("".join(kept).split())
