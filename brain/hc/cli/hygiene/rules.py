"""Detectors for `make hygiene` (F174, contract §1.2). Pure: text in, hits out. Every pattern is bounded.

Key shapes, assignments and URL credentials come from `hc.core.redact` (one pattern set, F087), searched
separately. The hit `value` is used only for the fingerprint and is never printed.
"""

import bisect
import re
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from hc.core import redact

RULES = ("secret.key", "secret.assign", "secret.env", "pii.email", "pii.name", "path.local", "scan.large")
MASK = "[redacted]"
MIN_KEY_BODY = 16
MIN_ASSIGN = 12
MIN_PASSWORD = 4

_KEY_PREFIX = re.compile(r"(?i)(?:sk|rk)\s*[-_]\s*|aiza|xai-|gsk_|xox[a-z]-|gh[pousr]_")
# Vendor shapes, each with the literal(s) every match contains: a pattern runs only when one is present,
# which keeps the full-history scan fast without changing what matches.
_VENDOR: tuple[tuple[tuple[str, ...], re.Pattern[str]], ...] = tuple(
    (hints, re.compile(pattern))
    for hints, pattern in (
        (("AKIA", "ASIA"), r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        (("github_pat_",), r"\bgithub_pat_[A-Za-z0-9_]{22,255}"),
        (("glpat-",), r"\bglpat-[A-Za-z0-9_\-]{20,64}"),
        (("hf_",), r"\bhf_[A-Za-z0-9]{30,64}"),
        (("npm_",), r"\bnpm_[A-Za-z0-9]{36}\b"),
        (("ya29.",), r"\bya29\.[0-9A-Za-z_\-]{20,2048}"),
        (("GOCSPX-",), r"\bGOCSPX-[A-Za-z0-9_\-]{20,64}"),
        (("SG.",), r"\bSG\.[A-Za-z0-9_\-]{16,32}\.[A-Za-z0-9_\-]{16,64}"),
        (("eyJ",), r"\beyJ[A-Za-z0-9_\-]{10,4096}\.eyJ[A-Za-z0-9_\-]{10,8192}\.[A-Za-z0-9_\-]{10,2048}"),
        (("PRIVATE KEY",), r"-----BEGIN (?:[A-Z0-9]+ ){0,3}PRIVATE KEY(?: BLOCK)?-----"),
        # Slack app-level, rotating and workflow tokens, incoming webhook URLs (docs.slack.dev, 2026-12-17)
        (("xapp-",), r"\bxapp-\d-[A-Za-z0-9\-]{10,255}"),
        (("xoxe.x",), r"\bxoxe\.x[a-z]{3}-[A-Za-z0-9\-]{10,255}"),
        (("xwfp-",), r"\bxwfp-[A-Za-z0-9\-]{10,255}"),
        (
            ("hooks.slack.com/",),
            r"\bhooks\.slack\.com/(?:services|triggers|workflows)/T[A-Z0-9]{6,32}/[A-Za-z0-9/]{8,128}",
        ),
        # Stripe webhook signing secret (docs.stripe.com/webhooks, 2026-12-17)
        (("whsec_",), r"\bwhsec_[A-Za-z0-9+/=]{20,128}"),
        # Not on the vendors' pages (ADR 0028): Google OAuth refresh tokens, Amazon Bedrock API keys
        (("1//",), r"(?<![\w:/])1//[0-9A-Za-z_\-]{30,512}"),
        (("ABSK",), r"\bABSK[A-Za-z0-9+/=]{32,1024}"),
        (("bedrock-api-key-",), r"\bbedrock-api-key-[A-Za-z0-9+/=%._\-]{20,4096}"),
    )
)
# Where an assignment's value starts: after the first `:`/`=` (or `bearer`), quotes and an auth scheme.
_VALUE_START = re.compile(
    r"(?is)^.*?(?:[:=]|\bbearer\b|(?:key|token|secret)[\"']?\s)[\s\"':=]*(?:(?:basic|bearer|token)\s+)?"
)
_VALUE = re.compile(r"[^\s\"'`]{1,4096}")
_PLACEHOLDER_START = ("<", "$", "{", "%", "[")
_PLACEHOLDER_PARTS = ("xxx", "***", "...", "…", "redacted", "your_", "your-", "changeme", "example")
_WEAK_PASSWORDS = frozenset({"pass", "password", "passwd", "***"})

_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9._%+\-]{1,64})@((?:[A-Za-z0-9\-]{1,63}\.){1,8}([A-Za-z]{2,63}))"
    r"(?![A-Za-z0-9\-])"
)
_NOREPLY_LOCAL = frozenset({"noreply", "no-reply", "donotreply", "do-not-reply", "git"})
_RESERVED_DOMAINS = ("example.com", "example.net", "example.org")
_RESERVED_TLDS = frozenset({"example", "test", "invalid", "localhost"})
_FILE_TLDS = frozenset(
    {"png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "pdf", "json", "md", "txt", "py", "swift", "js", "ts"}
    | {"html", "css", "yml", "yaml", "toml", "plist", "sh"}
)

_SEG = r"[^/\\\s\"'`<>|:;,()\[\]]{1,128}"
_LOCAL = re.compile(
    rf"(?<![A-Za-z0-9_.\-])/(?:Users|home)/({_SEG})"
    rf"|\b[A-Za-z]:\\{{1,2}}Users\\{{1,2}}({_SEG})"
    rf"|(?<![A-Za-z0-9_.\-])/private/(?:tmp|var/folders)/({_SEG})"
    rf"|(?<![A-Za-z0-9_.\-])/var/folders/({_SEG})"
)
_USER_TEMPLATES = frozenset(
    {"Shared", "$USER", "${USER}", "...", "…", "*", "USER", "USERNAME", "you", "yourname"}
)
_PATH_HINTS = ("/Users/", "/home/", "Users\\", "/private/", "/var/folders/")  # cheap prefilter
_TMP_TEMPLATES = frozenset({"...", "…", "*"})

# Format (Cf) characters: zero-width, bidi, soft hyphen, tags. Removed before matching, as redact does.
_FORMAT = re.compile("[­؀-؅؜۝܏᠎​-‏‪-‮⁠-⁤⁦-⁯﻿￹-￻\U000110bd\U0001d173-\U0001d17a\U000e0001\U000e0020-\U000e007f]")
_SURROGATE = re.compile("[\ud800-\udfff]")


@dataclass(frozen=True)
class Hit:
    rule: str
    start: int
    end: int
    line: int
    value: str


def fold(text: str) -> str:
    """NFKC and no format characters, so neither a full-width letter nor a zero-width space hides a match."""
    if text.isascii():
        return text
    return _FORMAT.sub("", unicodedata.normalize("NFKC", _SURROGATE.sub("�", text)))


def compile_names(names: Sequence[str]) -> re.Pattern[str] | None:
    """One whole-word, case-folded pattern for the deny list; spaces in a name match any whitespace."""
    parts = {r"\s+".join(re.escape(word) for word in fold(n).casefold().split()) for n in names}
    parts.discard("")
    if not parts:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(sorted(parts, key=len, reverse=True)) + r")(?!\w)")


def _placeholder(value: str) -> bool:
    low = value.lower()
    return value.startswith(_PLACEHOLDER_START) or any(part in low for part in _PLACEHOLDER_PARTS)


def _overlaps(start: int, end: int, spans: Sequence[tuple[int, int]]) -> bool:
    return any(s < end and start < e for s, e in spans)


def _email_ok(local: str, domain: str) -> bool:
    d, tld = domain.lower(), domain.rsplit(".", 1)[-1].lower()
    return (
        d == "users.noreply.github.com"
        or local.lower() in _NOREPLY_LOCAL
        or any(d == r or d.endswith("." + r) for r in _RESERVED_DOMAINS)
        or tld in _RESERVED_TLDS
    )


@dataclass(frozen=True)
class Detectors:
    env_values: tuple[str, ...] = ()
    names: re.Pattern[str] | None = None

    def scan(self, text: str, *, binary: bool = False) -> list[Hit]:
        """Every hit in `text` (folded first unless binary), with 1-based line numbers."""
        t = text if binary else fold(text)
        found = list(self._spans(t, binary))
        if not found:
            return []
        newlines = [m.start() for m in re.finditer("\n", t)]
        return [
            Hit(r, s, e, bisect.bisect_left(newlines, s) + 1, v) for r, s, e, v in sorted(found, key=_order)
        ]

    def mask(self, text: str) -> str:
        """`text` with each hit replaced by MASK; the whole text if folding changed it and anything hit."""
        hits = self.scan(text)
        if not hits:
            return text
        if fold(text) != text or any(h.end < 0 for h in hits):
            return MASK
        out: list[str] = []
        done = 0
        for h in hits:  # sorted by start; overlapping or touching hits share one MASK
            if h.start > done or not out:
                out += [text[done : h.start], MASK]
            done = max(done, h.end)
        return "".join(out) + text[done:]

    def _spans(self, t: str, binary: bool) -> Iterator[tuple[str, int, int, str]]:
        keys = list(self._keys(t))
        yield from keys
        taken = [(s, e) for _, s, e, _ in keys]
        if not binary:
            yield from self._assignments(t, taken)
        for value in self.env_values:
            at = t.find(value)
            while at != -1:
                yield "secret.env", at, at + len(value), value
                at = t.find(value, at + 1)
        for start, end, value in self._emails(t):
            if not _overlaps(start, end, taken):
                yield "pii.email", start, end, value
        yield from self._names(t)
        yield from self._paths(t)

    def _keys(self, t: str) -> Iterator[tuple[str, int, int, str]]:
        for m in redact.KEY_SHAPE_RE.finditer(t):
            prefix = _KEY_PREFIX.match(m.group(0))
            if len(m.group(0)) - (prefix.end() if prefix else 0) >= MIN_KEY_BODY:
                yield "secret.key", m.start(), m.end(), m.group(0)
        spans: list[tuple[int, int]] = []
        for hints, pattern in _VENDOR:
            if any(h in t for h in hints):
                for m in pattern.finditer(t):
                    if not _overlaps(m.start(), m.end(), spans):  # `xoxe.xapp-…` holds `xapp-…`
                        spans.append(m.span())
                        yield "secret.key", m.start(), m.end(), m.group(0)
        for m in redact.URL_CREDENTIAL_RE.finditer(t) if "//" in t else ():
            text = m.group(0)
            begin = text.find("://") + 3
            userinfo = text[begin : text.find("@", begin)]
            if "/" in userinfo or ":" not in userinfo:
                continue
            password = userinfo.split(":", 1)[1]
            if len(password) < MIN_PASSWORD or password.lower() in _WEAK_PASSWORDS or _placeholder(password):
                continue
            yield "secret.key", m.start() + begin, m.start() + begin + len(userinfo), userinfo

    def _assignments(self, t: str, taken: list[tuple[int, int]]) -> Iterator[tuple[str, int, int, str]]:
        for m in redact.ASSIGNMENT_RE.finditer(t):
            lead = _VALUE_START.match(m.group(0))
            if lead is None:
                continue
            value = _VALUE.match(t, m.start() + lead.end())
            if value is None:
                continue
            v, start, end = value.group(0), value.start(), value.end()
            if len(v) < MIN_ASSIGN or _placeholder(v) or _overlaps(start, end, taken):
                continue
            if any(c.isalpha() for c in v) and any(c.isdigit() for c in v):
                yield "secret.assign", start, end, v

    def _emails(self, t: str) -> Iterator[tuple[int, int, str]]:
        for m in _EMAIL.finditer(t) if "@" in t else ():
            local, domain, tld = m.group(1), m.group(2), m.group(3)
            end = m.end()
            if tld.lower() in _FILE_TLDS:  # a file name like `<local>@<host>.dev.md` holds an address
                if domain.count(".") < 2:
                    continue
                domain = domain.rsplit(".", 1)[0]
                end -= len(tld) + 1
            if not _email_ok(local, domain):
                yield m.start(), end, f"{local}@{domain}"

    def _names(self, t: str) -> Iterator[tuple[str, int, int, str]]:
        if self.names is None:
            return
        low = t.casefold()
        same = len(low) == len(t)
        for m in self.names.finditer(low):
            # When casefolding changed the length, the offsets don't map back: mark the hit as whole-text.
            yield (
                ("pii.name", m.start(), m.end(), m.group(0))
                if same
                else ("pii.name", m.start(), -1, m.group(0))
            )

    def _paths(self, t: str) -> Iterator[tuple[str, int, int, str]]:
        for m in _LOCAL.finditer(t) if any(p in t for p in _PATH_HINTS) else ():
            user = m.group(1) or m.group(2)
            if user is not None:
                if user in _USER_TEMPLATES:
                    continue
            else:
                seg = m.group(3) or m.group(4) or ""
                if seg in _TMP_TEMPLATES or seg.startswith(("$", "{")):
                    continue
            yield "path.local", m.start(), m.end(), m.group(0)


def _order(hit: tuple[str, int, int, str]) -> tuple[int, str]:
    return hit[1], hit[0]
