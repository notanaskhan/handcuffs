"""Session token (ADR 0003): one per brain launch, compared in constant time, never logged."""

import hmac
import re
import secrets

_HEX64 = re.compile(r"[0-9a-f]{64}")


def new_session_token() -> str:
    return secrets.token_hex(32)


def tokens_match(expected: str, given: object) -> bool:
    if not isinstance(given, str) or not given.isascii() or len(given) != len(expected):
        return False
    return hmac.compare_digest(expected.encode("ascii"), given.encode("ascii"))


def is_key(value: object) -> bool:
    return type(value) is str and _HEX64.fullmatch(value) is not None
