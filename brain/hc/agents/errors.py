"""Fixed agent profile errors (F108). A message names a known field path and a fixed problem only: unknown
key names and values are never echoed. Callers raise outside any `except` block, so no
`__cause__`/`__context__` carries file text or a library error."""

__all__ = ["ProfileError", "fail"]

MISSING = "missing"
TYPE = "wrong type"
EMPTY = "empty"
TOO_LONG = "too long"
TOO_MANY = "too many entries"
CHARS = "bad characters"
FORMAT = "bad format"
DUPLICATE = "duplicate entry"
UNKNOWN = "unknown field"
SECRET = "looks like a secret"
ID_MISMATCH = "does not match the file name"
NEWER = "made by a newer version of handcuffs"
SELF_APP = "must not be a handcuffs app"
BOTH_KEYS = "set only one of key_env and key_keychain"
NOT_JSON = "not valid JSON"
NOT_UTF8 = "not UTF-8"
DUP_KEY = "duplicate key"


class ProfileError(Exception):
    """An agent profile is missing, unsafe to read, or invalid. The message never holds a value."""


def fail(path: str, problem: str) -> ProfileError:
    """`agent profile <path>: <problem>`, or `agent profile: <problem>` for the whole file."""
    return ProfileError(f"agent profile {path}: {problem}" if path else f"agent profile: {problem}")
