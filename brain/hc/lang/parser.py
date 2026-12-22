"""Command language parser (plan.md section 4.2). One line in, one Command / ParseError / None out.

parse_line never raises: bad lines become ParseError items that are reported back to the planner.
Text limits match the wire (protocol/schema/defs) so a parsed command always fits in a message.
"""

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from hc.core.action import Verb
from hc.core.ignorable import is_ignorable
from hc.core.printable import ESCAPED_CATEGORIES

TEXT_MAX, FIND_MAX, APP_MAX = 2000, 200, 255
WAIT_MAX_MS, SCROLL_MAX = 2000, 50
EXCERPT_MAX = 80
_REF = re.compile(r"e[0-9]{1,6}")
_COMBO = re.compile(r"[a-z0-9+]{1,40}")
_INT = re.compile(r"(-?)([0-9]+)")
_INT_DIGITS_MAX = 9  # never hand int() a huge string (Python raises past 4,300 digits)
_OVER_MAX = 10**_INT_DIGITS_MAX
# Bidi embedding/override/isolate controls: they reorder printed text ("Trojan Source" spoofing).
_BIDI = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_LINE_SEPARATORS = frozenset("\u2028\u2029")


def _is_control(c: str) -> bool:
    """C0 and C1 controls and DEL (Unicode category Cc)."""
    return unicodedata.category(c) == "Cc"


_ESCAPES = {'"': '"', "\\": "\\", "n": "\n"}


@dataclass(frozen=True, slots=True)
class Command:
    __hash__ = None  # type: ignore[assignment]  # args mapping is not hashable

    verb: Verb
    line_no: int
    target: str | None = None
    args: Mapping[str, str | int] = field(default_factory=lambda: MappingProxyType({}))
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ParseError:
    line_no: int
    message: str
    excerpt: str


class _Bad(Exception):
    pass


@dataclass(frozen=True, slots=True)
class _Tok:
    text: str
    quoted: bool


def _tokenize(line: str) -> list[_Tok]:
    tokens: list[_Tok] = []
    i, n = 0, len(line)
    while i < n:
        c = line[i]
        if c in " \t":
            i += 1
        elif c == "#":
            break
        elif c == '"':
            out: list[str] = []
            i += 1
            while True:
                if i >= n:
                    raise _Bad("unterminated string")
                c = line[i]
                if c == '"':
                    break
                if c == "\\":
                    if i + 1 >= n or line[i + 1] not in _ESCAPES:
                        raise _Bad('unknown escape: only \\" \\\\ \\n are allowed')
                    out.append(_ESCAPES[line[i + 1]])
                    i += 2
                    continue
                if _is_control(c) or c in _LINE_SEPARATORS:
                    raise _Bad("control or line-separator character inside a string (use \\n for a newline)")
                if c in _BIDI:
                    raise _Bad("bidirectional override character inside a string")
                if 0xD800 <= ord(c) <= 0xDFFF:
                    raise _Bad("lone surrogate inside a string")
                out.append(c)
                i += 1
            tokens.append(_Tok("".join(out), quoted=True))
            i += 1
            if i < n and line[i] not in " \t#":
                raise _Bad("missing space after string")
        else:
            start = i
            while i < n and line[i] not in ' \t#"':
                if _is_control(line[i]):
                    raise _Bad("control character in line")
                i += 1
            if i < n and line[i] == '"':
                raise _Bad("quote inside a word")
            tokens.append(_Tok(line[start:i], quoted=False))
    return tokens


def _word(tok: _Tok, what: str) -> str:
    if tok.quoted:
        raise _Bad(f"{what} must not be quoted")
    return tok.text


def _ref(tok: _Tok) -> str:
    text = _word(tok, "element ref")
    if not _REF.fullmatch(text):
        raise _Bad(f"bad element ref {text[:20]!r}: expected e<number>")
    return text


def _string(tok: _Tok, what: str, limit: int, allow_empty: bool = False) -> str:
    if not tok.quoted:
        raise _Bad(f'{what} must be a "quoted string"')
    if not tok.text and not allow_empty:
        raise _Bad(f"{what} must not be empty")
    if len(tok.text) > limit:
        raise _Bad(f"{what} longer than {limit} characters")
    return tok.text


def _int(tok: _Tok, what: str) -> int:
    """ASCII whole number; anything longer than 9 digits counts as 10**9 (callers clamp)."""
    text = _word(tok, what)
    match = _INT.fullmatch(text)
    if not match:
        raise _Bad(f"{what} must be a whole number (digits 0-9)")
    sign, digits = match.groups()
    value = _OVER_MAX if len(digits) > _INT_DIGITS_MAX else int(digits)
    return -value if sign else value


def _shown(value: int) -> str:
    return f"more than {_OVER_MAX - 1}" if value >= _OVER_MAX else str(value)


def _arity(toks: list[_Tok], low: int, high: int) -> None:
    if not low <= len(toks) <= high:
        expected = str(low) if low == high else f"{low}-{high}"
        raise _Bad(f"expected {expected} argument(s), got {len(toks)}")


Parsed = tuple[str | None, dict[str, str | int], list[str]]


def _tap(t: list[_Tok]) -> Parsed:
    _arity(t, 1, 1)
    return _ref(t[0]), {}, []


FOCUS_WORD = "focus"  # interact: `put focus "<text>"` types into whatever has keyboard focus (target None)


def _put(t: list[_Tok]) -> Parsed:
    """`put <ref> "<text>" [where]`, or `put focus "<text>" [where]`: the element focused right then, judged
    on a fresh look before the gate (hc.session.focus_put); a put with no target is never anything else."""
    _arity(t, 2, 4)
    target = None if not t[0].quoted and t[0].text == FOCUS_WORD else _ref(t[0])
    where = [_word(x, "position") for x in t[2:]]
    text = _string(t[1], "text", TEXT_MAX, allow_empty=tuple(where) == ("replace",))
    positions = {(): "end", ("at", "end"): "end", ("at", "start"): "start",
                 ("at", "selection"): "selection", ("replace",): "replace"}  # fmt: skip
    if tuple(where) not in positions:
        raise _Bad("position must be: at end | at start | at selection | replace")
    at = positions[tuple(where)]
    if at == "replace" and "\n" in text:
        raise _Bad("replace is for single-line fields: text must not contain a newline")
    return target, {"text": text, "at": at}, []


def _keys(t: list[_Tok]) -> Parsed:
    _arity(t, 1, 1)
    combo = _word(t[0], "key combo")
    if not _COMBO.fullmatch(combo):
        raise _Bad("key combo must look like cmd+shift+n (lowercase)")
    return None, {"combo": combo}, []


def _scroll(t: list[_Tok]) -> Parsed:
    _arity(t, 2, 3)
    where = _word(t[0], "scroll target")
    target = None if where == "window" else _ref(t[0])
    direction = _word(t[1], "direction")
    if direction not in ("up", "down", "left", "right"):
        raise _Bad("direction must be up, down, left or right")
    amount = _int(t[2], "amount") if len(t) == 3 else 1
    if amount < 1:
        raise _Bad("amount must be at least 1")
    warnings = []
    if amount > SCROLL_MAX:
        warnings.append(f"scroll amount {_shown(amount)} clamped to {SCROLL_MAX}")
        amount = SCROLL_MAX
    return target, {"direction": direction, "amount": amount}, warnings


def _pick(t: list[_Tok]) -> Parsed:
    _arity(t, 2, 2)
    return _ref(t[0]), {"item": _string(t[1], "item", TEXT_MAX)}, []


def _one_string(key: str, limit: int, single_line: bool = False) -> Callable[[list[_Tok]], Parsed]:
    def parse(t: list[_Tok]) -> Parsed:
        _arity(t, 1, 1)
        value = _string(t[0], key, limit)
        if single_line and "\n" in value:
            raise _Bad(f"{key} must be a single line")
        return None, {key: value}, []

    return parse


HIDDEN_APP_CHAR = "app name holds an invisible, control or unassigned character"


def _launch(t: list[_Tok]) -> Parsed:
    """F192 D11: an app name holding a character the catalog's name scrub refuses (control, format, bidi,
    zero-width, unassigned, default-ignorable, an extra blank) is refused here; the gate refuses it again."""
    target, args, warnings = _one_string("app", APP_MAX, single_line=True)(t)
    name = args["app"]
    if not isinstance(name, str) or any(
        unicodedata.category(c) in ESCAPED_CATEGORIES or is_ignorable(c) for c in name
    ):
        raise _Bad(HIDDEN_APP_CHAR)
    return target, args, warnings


def _wait(t: list[_Tok]) -> Parsed:
    _arity(t, 1, 1)
    ms = _int(t[0], "wait time")
    if ms < 0:
        raise _Bad("wait time must not be negative")
    if ms > WAIT_MAX_MS:
        return None, {"ms": WAIT_MAX_MS}, [f"wait {_shown(ms)} ms clamped to {WAIT_MAX_MS}"]
    return None, {"ms": ms}, []


def _look(t: list[_Tok]) -> Parsed:
    _arity(t, 0, 0)
    return None, {}, []


_VERBS: dict[Verb, Callable[[list[_Tok]], Parsed]] = {
    Verb.TAP: _tap,
    Verb.PUT: _put,
    Verb.KEYS: _keys,
    Verb.SCROLL: _scroll,
    Verb.PICK: _pick,
    Verb.FIND: _one_string("text", FIND_MAX, single_line=True),
    Verb.LAUNCH: _launch,
    Verb.WAIT: _wait,
    Verb.LOOK: _look,
    Verb.ASK: _one_string("text", TEXT_MAX),
    Verb.SAY: _one_string("text", TEXT_MAX),
    Verb.DONE: _one_string("text", TEXT_MAX),
    Verb.FAIL: _one_string("text", TEXT_MAX),
}
VERB_WORDS = frozenset(verb.value for verb in _VERBS)  # the planner's verbs (never bring_forward)


def safe_excerpt(text: str) -> str:
    """Printable, short copy of a line: control characters and surrogates escaped, then cut to 80."""
    out = []
    for c in text[: EXCERPT_MAX * 2]:
        code = ord(c)
        if _is_control(c):
            out.append(f"\\x{code:02x}" if code < 256 else f"\\u{code:04x}")
        elif 0xD800 <= code <= 0xDFFF or unicodedata.category(c) == "Cf" or c in _LINE_SEPARATORS:
            out.append(f"\\u{code:04x}")
        else:
            out.append(c)
    return "".join(out)[:EXCERPT_MAX]


def parse_line(text: str, line_no: int) -> Command | ParseError | None:
    """Parse one planner line. None for blank or comment-only lines; never raises."""
    if not isinstance(line_no, int) or isinstance(line_no, bool) or line_no < 1:
        return ParseError(0, "line number must be a positive int (caller error)", "")
    if not isinstance(text, str):
        return ParseError(line_no, f"line must be text, got {type(text).__name__}", "")
    excerpt = safe_excerpt(text)
    try:
        tokens = _tokenize(text)
        if not tokens:
            return None
        head = tokens[0]
        if head.quoted or head.text not in _VERBS:  # F053: never a runtime-only verb (bring_forward)
            return ParseError(line_no, f"unknown verb {head.text[:20]!r}", excerpt)
        target, args, warnings = _VERBS[Verb(head.text)](tokens[1:])
        return Command(Verb(head.text), line_no, target, MappingProxyType(args), tuple(warnings))
    except _Bad as bad:
        return ParseError(line_no, str(bad), excerpt)
    except Exception as unexpected:  # contract: never raise on any input
        return ParseError(line_no, f"internal parser error: {type(unexpected).__name__}", excerpt)
