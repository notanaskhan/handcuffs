"""Canonical JSON bytes (docs/sprints/F001.md), shared by the wire codec and the gate-ticket MAC (F037).

`json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)` in UTF-8, no trailing newline. Keys
sort by code point, which is also UTF-8 byte order (the Swift writer sorts bytes). Only protocol values are
accepted: None, bool, int, str, and lists/dicts of them with str keys. A float, a non-str key or a lone
surrogate raises (TypeError or ValueError), so two writers can never disagree on the bytes.
"""

import json

_MAX_DEPTH = 64


def _check(value: object, depth: int) -> None:
    if depth > _MAX_DEPTH:
        raise ValueError("canonical JSON nested too deeply")
    if value is None or isinstance(value, bool | int | str):
        return
    if isinstance(value, list | tuple):
        for item in value:
            _check(item, depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError("canonical JSON keys must be str")
            _check(item, depth + 1)
        return
    raise TypeError(f"canonical JSON can't hold {type(value).__name__}")


def canonical_bytes(value: object) -> bytes:
    _check(value, 0)
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return text.encode("utf-8")  # a lone surrogate raises UnicodeEncodeError (a ValueError) here
