"""Mask secrets in text before it leaves the brain: errors, logs, CLI output (spec S-11; F085, F087).

One pattern set, two shapes of output:
- `scrub(text)`: a short, one-line message (errors). At most SCAN_LEN characters are looked at, a token cut
  by that limit is dropped, controls become spaces and the result is capped at MAX_LEN;
- `scrub_text(text)`: the entry point for longer text (logs, tracebacks, CLI output). Lines are kept and
  nothing is truncated; text over LOG_CAP is replaced whole by TOO_LARGE, so no key past any scan limit
  can slip through.

What is masked, always with the fixed MASK (never a prefix or a length):
- key shapes: `sk-`/`sk_`/`rk-` (incl. `sk-ant-`, `sk-proj-`), `AIza`, `xai-`, `gsk_`, Slack `xox?-`,
  GitHub `gh?_`;
- `bearer <token>`, and `<name>: value` / `<name>=value` for authorization, x-api-key, x-goog-api-key,
  api_key, access_token, token, secret, password and key (so `?key=` and `&api_key=` URL parameters too);
- a 32+ character token (letters, digits, `._~+/=-`) right after `key`, `token`, `secret` or `bearer`;
- credentials in a URL (`scheme://user:pw@host`);
- the exact current value of every set `HC_*` env variable (the `check_key_env` name shape), 8 characters
  or more, read on every call and never cached.

Over-masking is accepted and documented: any run of 32+ `[A-Za-z0-9_-]` is masked, so UUIDs and long
hashes in ordinary text come out as MASK, and `<anything>key: value` masks the value.

Before matching, text is NFKC-folded (full-width letters become ASCII), format characters (zero-width,
bidi) are removed and controls become spaces (`scrub_text` keeps `\\n`), so none of them can split a key.
Every pattern is bounded or anchored, so the time is linear in the (capped) input length.

Exact `HC_*` values and pattern matches are found on the same text and their union is masked, so an
env value that overlaps a pattern (or another value) can't break a match apart.

Known limits (not masked, or not reliably):
- keys under 8 characters that match no pattern (the exact-value rule skips them);
- percent-encoded or JSON-escaped forms that split a key or a header name (`sk%2D...`, `x\\u002dapi-key`),
  including JSON-escaped URL credentials (`https:\\/\\/user:pw@host`);
- bare base64 with `+` or `/` and no key word before it, when no `[A-Za-z0-9_-]` run reaches 32;
- a key split by a newline (`scrub_text` keeps lines) or by a character that is not a format (Cf)
  character, such as a space inside the key;
- homoglyph prefixes that NFKC doesn't fold (`sk-` spelled with a Cyrillic s);
- URL-credential passwords longer than 256 characters that contain punctuation (the cap that keeps the
  URL pattern linear).

`has_secret(text)` answers "would anything here be masked?" for values that must never hold a key (agent
profiles, F108). It uses the same folded pattern set, but compares only the values of **key-shaped** env
names, `HC_<PROVIDER>_*` (the routing rule every key env follows), so non-secret variables such as
`HC_PRIVATE_APP` never make a value fail (F108 Rev 2 item 2). `scrub`/`scrub_text` still mask every `HC_*`
value. `long_runs=False` skips only the generic 32+ `[A-Za-z0-9_-]` run (model ids, F108 ADR 0012).

`scrub_text` also withholds spoken card numbers, one-time codes and passwords (hc.core.withheld, plan.md § 9),
so a transcript that reaches a log line never carries one.

`ScrubHandlerFilter` applies `scrub_text` to log records. It goes on handlers (`install(handler)`), never
on loggers: a record logged on a child logger such as `hc.server` skips the filters of `hc`. `install`
moves the handler's level into the filter, so every record that reaches the handler is scrubbed before
its level is checked and can't go on, raw, to a later handler. Stdlib only.
"""

import logging
import os
import re
import unicodedata
from collections.abc import Sequence

from hc.core import withheld

MASK = "[redacted]"
TOO_LARGE = "[log record too large]"
MAX_LEN = 200
SCAN_LEN = 4096
LOG_CAP = 65_536
MIN_ENV_VALUE = 8
_ENV_NAME = re.compile(r"HC_[A-Z0-9_]+")
# Named sub-patterns (F174): the hygiene scan searches key shapes, assignments and URL credentials
# separately. `_SECRETS` joins them in the original order; a test pins its source byte for byte.
_KEY_SRC = (
    r"\b(?:sk|rk)\s*[-_]\s*[a-z0-9_\-]+|\baiza[a-z0-9_\-]+|\bxai-[a-z0-9_\-]+|\bgsk_[a-z0-9_\-]+"
    r"|\bxox[a-z]-[a-z0-9\-]+|\bgh[pousr]_[a-z0-9_]+"
)
_BEARER_SRC = r"\bbearer\s*\S+"
_ASSIGN_SRC = (
    r"\b[A-Za-z0-9_\-]{0,24}?(?:x-goog-api-key|x-api-key|authorization|api[_-]?key|access[_-]?token|token|secret|password|passwd|pwd"
    r"|key)[\"']?\s*[:=]\s*[\"']?(?:(?:basic|bearer|token)\s+)?[^\s\"',}]+"
    r"|(?:key|token|secret|bearer)[\"']?[\s:=\"']{1,6}[A-Za-z0-9._~+/=\-]{32,}"
)
_URL_CRED_SRC = r"\b[a-z][a-z0-9+.\-]{0,30}://[^\s@]{1,256}@\S*"
_LONG_RUN_SRC = r"[A-Za-z0-9_\-]{32,}"
_SECRETS = re.compile(
    "(?i)(?:" + "|".join((_KEY_SRC, _BEARER_SRC, _ASSIGN_SRC, _URL_CRED_SRC, _LONG_RUN_SRC)) + ")"
)
KEY_SHAPE_RE = re.compile(f"(?i){_KEY_SRC}")  # read-only, for the F174 hygiene scan
ASSIGNMENT_RE = re.compile(f"(?i){_BEARER_SRC}|{_ASSIGN_SRC}")
URL_CREDENTIAL_RE = re.compile(f"(?i){_URL_CRED_SRC}")
_TAIL = re.compile(r"\S*$")
_NO_LONG_RUN = re.compile(_SECRETS.pattern.replace(r"|[A-Za-z0-9_\-]{32,})", ")"))
KEY_PROVIDERS = ("anthropic", "gemini", "openai", "openrouter", "ollama", "lmstudio", "vllm")
# F095, ADR 0088: [stt]-only providers with a key env (HC_WHISPER_CPP_*, HC_DEEPGRAM_*)
STT_KEY_PROVIDERS = ("whisper_cpp", "deepgram")
_KEY_ENV_NAME = re.compile(
    rf"HC_(?:{'|'.join(p.upper() for p in KEY_PROVIDERS + STT_KEY_PROVIDERS)})_[A-Z0-9_]+"
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")
_CONTROL_BUT_NEWLINE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]+")


def _plain(text: str) -> str:
    """NFKC (full-width key prefixes become ASCII), then format characters (zero-width, bidi) removed."""
    if text.isascii():
        return text  # NFKC leaves ASCII as it is, and ASCII has no format (Cf) characters
    folded = unicodedata.normalize("NFKC", text)
    return "".join(c for c in folded if c.isascii() or unicodedata.category(c) != "Cf")


def _env_values() -> list[str]:
    """Current values of set `HC_*` variables, 8+ characters (as `read_key` trims them), longest first."""
    values = {v.strip(" \t") for name, v in os.environ.items() if _ENV_NAME.fullmatch(name)}
    return sorted((v for v in values if len(v) >= MIN_ENV_VALUE), key=len, reverse=True)


def _spans(text: str) -> list[tuple[int, int]]:
    """Every exact HC_* value occurrence (overlaps included) and every pattern match, in the same text."""
    spans = [m.span() for m in _SECRETS.finditer(text)]
    for value in _env_values():
        at = text.find(value)
        while at != -1:
            spans.append((at, at + len(value)))
            at = text.find(value, at + 1)
    return sorted(spans)


def _mask(text: str) -> str:
    """One MASK per merged run of overlapping or touching spans."""
    out: list[str] = []
    done = 0
    for start, end in _spans(text):
        if start > done or not out:
            out += [text[done:start], MASK]
        done = max(done, end)
    return "".join(out) + text[done:]


def scrub(text: str) -> str:
    """A short one-line message: SCAN_LEN looked at, controls to spaces, secrets masked, MAX_LEN cap."""
    cut = text[:SCAN_LEN]
    if len(text) > SCAN_LEN:
        cut = _TAIL.sub("", cut)  # a token cut in half can't be recognised: drop the partial word
    spaced = _CONTROL.sub(" ", _plain(cut))  # before matching, so a control can't split a key
    cleaned = _mask(spaced).strip()
    if not cleaned and text.strip():
        return MASK  # e.g. one token longer than SCAN_LEN, dropped whole: say so, never return ""
    return cleaned if len(cleaned) <= MAX_LEN else cleaned[: MAX_LEN - 1] + "…"


def scrub_text(text: str) -> str:
    """Longer text, lines kept and nothing truncated; over LOG_CAP (before or after folding) it is
    replaced whole by TOO_LARGE."""
    if len(text) > LOG_CAP:
        return TOO_LARGE
    plain = _plain(text)
    if len(plain) > LOG_CAP:
        return TOO_LARGE
    return withheld.scrub(_mask(_CONTROL_BUT_NEWLINE.sub(" ", plain)))  # spoken cards, codes, passwords too


def _bare(text: str) -> str:
    """For `has_secret` only: NFKD with combining marks (Mn) and format characters removed, so neither can
    split a key (`s\u0301k-…`). `scrub` keeps `_plain`, so its output never loses accents."""
    if text.isascii():
        return text
    folded = unicodedata.normalize("NFKD", text)
    return "".join(c for c in folded if c.isascii() or unicodedata.category(c) not in ("Mn", "Cf"))


def key_env_values() -> tuple[str, ...]:
    """Current values of set key-shaped `HC_<PROVIDER>_*` variables, 8+ characters, trimmed."""
    values = (v.strip(" \t") for name, v in os.environ.items() if _KEY_ENV_NAME.fullmatch(name))
    return tuple(v for v in values if len(v) >= MIN_ENV_VALUE)


def has_secret(text: str, *, long_runs: bool = True, keys: Sequence[str] | None = None) -> bool:
    """True if `text` holds anything shaped like a secret, or one of `keys` (default: `key_env_values()`,
    read now; pass them in to check many values against one reading). Linear in the length of `text`;
    callers cap the length first."""
    plain = _CONTROL_BUT_NEWLINE.sub(" ", _bare(text))
    if (_SECRETS if long_runs else _NO_LONG_RUN).search(plain):
        return True
    return contains_key(text, key_env_values() if keys is None else keys)


def contains_key(text: str, keys: Sequence[str]) -> bool:
    """True if `text` holds one of `keys`, both folded by `_bare`, so NFC and NFD forms (and combining marks
    or format characters inside either) still match (F108 security re-check)."""
    plain = _CONTROL_BUT_NEWLINE.sub(" ", _bare(text))
    return any(bare in plain for bare in (_bare(value) for value in keys) if bare)


_FORMATTER = logging.Formatter()


def _safe_str(value: object) -> str:
    try:
        return str(value)
    except Exception:
        return "[unprintable]"


class ScrubHandlerFilter(logging.Filter):
    """Formats the record's message, exception and stack, scrubs them and leaves only scrubbed text:
    `msg` is the scrubbed message, `args` is `()`, `exc_text` holds the scrubbed exception and stack,
    and `exc_info`/`stack_info` are cleared so no later formatter or handler sees the originals. Then
    the record passes only at `level` or above (the handler's own level, moved here by `install`)."""

    def __init__(self, level: int = logging.NOTSET) -> None:
        super().__init__()
        self.level = level

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            message = _safe_str(record.msg)  # args that don't fit the format are dropped
        extra: list[str] = []
        if record.exc_info and record.exc_info[1] is not None:
            extra.append(_FORMATTER.formatException(record.exc_info))
        elif record.exc_text:
            extra.append(record.exc_text)
        if record.stack_info:
            extra.append(record.stack_info)
        record.msg = scrub_text(message)
        record.args = ()
        record.exc_info = None
        record.exc_text = scrub_text("\n".join(extra)) if extra else None
        record.stack_info = None
        return record.levelno >= self.level


def install[H: logging.Handler](handler: H, level: int = logging.NOTSET) -> H:
    """Put a ScrubHandlerFilter first on `handler` (once), move the handler's level (or `level`, if
    higher) into it, set the handler to NOTSET, and return the handler."""
    scrubber = next((f for f in handler.filters if isinstance(f, ScrubHandlerFilter)), None)
    if scrubber is None:
        scrubber = ScrubHandlerFilter()
        handler.filters.insert(0, scrubber)
    scrubber.level = max(scrubber.level, handler.level, level)
    handler.setLevel(logging.NOTSET)
    return handler
