"""Strict JSON for agent profiles (F108): stdlib `json`, docs checked 2026-12-17 at
https://docs.python.org/3.14/library/json.html.

Reading refuses duplicate keys (`object_pairs_hook`) and NaN/Infinity (`parse_constant`); non-UTF-8,
malformed, too-deep (RecursionError) and too-long-integer (ValueError) input map to fixed messages raised
outside any `except` block. Writing is canonical: sorted keys, 2-space indent, UTF-8 (`ensure_ascii=False`)
and a trailing newline, so `dumps(loads(x))` of a canonical file is byte-identical.
"""

import contextlib
import json
from typing import Any

from hc.agents import errors as e


class _Duplicate(Exception):
    pass


class _Constant(Exception):
    pass


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise _Duplicate
        out[key] = value
    return out


def _constant(_name: str) -> Any:
    raise _Constant


def loads(raw: bytes) -> Any:
    """The parsed JSON value of `raw` (any JSON type; the schema checks the shape)."""
    text: str | None = None
    with contextlib.suppress(UnicodeDecodeError):
        text = raw.decode("utf-8")
    if text is None:
        raise e.fail("", e.NOT_UTF8)
    problem = ""
    value: Any = None
    try:
        value = json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except _Duplicate:
        problem = e.DUP_KEY
    except _Constant, ValueError, RecursionError:
        problem = e.NOT_JSON
    if problem:
        raise e.fail("", problem)
    return value


def dumps(data: dict[str, Any]) -> bytes:
    return (json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
