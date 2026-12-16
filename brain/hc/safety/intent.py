"""Intent classification: what an action would do, from the verb, the target and the text (plan.md 4.2).

Never from the model's own claims: a Command carries no intent and comments never reach it (F010). The gate
(F017/F038) calls classify() itself for every action; Action.intent is informational only. Target text is
untrusted and normalised first (hc.safety.text). When unsure, ask: consequential classes, unknown targets,
unknown keys and resolver failures set needs_confirm. Reasons carry rule ids and our own keywords only.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from hc.core.action import IntentClass, Verb
from hc.safety.text import has_phrase, normalise

IC = IntentClass
ALWAYS_CONFIRM = frozenset({IC.SEND, IC.DELETE, IC.QUIT, IC.SPEND, IC.CREDENTIAL})
# Checked in this order: the most consequential class wins when several match.
TAP_KEYWORDS: tuple[tuple[IntentClass, tuple[str, ...]], ...] = (
    (IC.SPEND, ("buy", "pay", "purchase", "checkout", "check out", "order", "subscribe", "donate")),
    (IC.DELETE, ("delete", "remove", "trash", "erase", "discard", "empty")),
    (IC.SEND, ("send", "submit", "post", "reply", "publish", "share", "tweet")),
    (IC.QUIT, ("quit", "exit", "log out", "sign out", "shut down", "restart")),
)
CREDENTIAL_WORDS = (
    "password",
    "passcode",
    "passphrase",
    "pin",
    "otp",
    "one time",
    "2fa",
    "mfa",
    "verification code",
    "security code",
    "recovery code",
    "recovery phrase",
    "seed phrase",
    "private key",
    "auth code",
    "authentication code",
    "access code",
    "cvv",
    "cvc",
    "card number",
    "api key",
    "token",
    "secret",
)
MODIFIERS = frozenset({"cmd", "alt", "ctrl", "shift", "fn"})
NAMED_KEYS = frozenset(
    {
        "return",
        "escape",
        "tab",
        "space",
        "delete",
        "forwarddelete",
        "up",
        "down",
        "left",
        "right",
        "home",
        "end",
        "pageup",
        "pagedown",
    }
    | {f"f{n}" for n in range(1, 21)}
)
KEY_ALIASES = {
    "command": "cmd",
    "meta": "cmd",
    "option": "alt",
    "opt": "alt",
    "control": "ctrl",
    "esc": "escape",
    "enter": "return",
    "backspace": "delete",
    "del": "forwarddelete",
}


def _combos(*specs: str) -> frozenset[frozenset[str]]:
    return frozenset(frozenset(spec.split("+")) for spec in specs)


KEY_CLASSES: tuple[tuple[IntentClass, frozenset[frozenset[str]]], ...] = (
    (
        IC.QUIT,
        _combos(
            "cmd+q",
            "cmd+alt+escape",
            "cmd+w",
            "cmd+shift+q",
            "cmd+alt+shift+q",
            "ctrl+cmd+q",
            "cmd+shift+w",
            "cmd+alt+w",
        ),
    ),
    (
        IC.DELETE,
        _combos(
            "cmd+delete",
            "shift+delete",
            "cmd+shift+delete",
            "fn+delete",
            "cmd+forwarddelete",
            "shift+forwarddelete",
            "cmd+d",
            "cmd+x",
        ),
    ),
    (IC.SEND, _combos("cmd+return", "ctrl+return", "cmd+shift+d")),
    (IC.TYPE, _combos("cmd+v")),
)
FOCUS_KEYS = frozenset({"delete", "forwarddelete", "space", "return"})
EDITABLE_ROLES = frozenset({"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"})
SECURE_ROLES = frozenset({"AXSecureTextField"})
VERB_CLASS = {
    Verb.SCROLL: IC.NAVIGATE,
    Verb.FIND: IC.READ,
    Verb.LOOK: IC.READ,
    Verb.WAIT: IC.READ,
    Verb.ASK: IC.READ,
    Verb.SAY: IC.READ,
    Verb.DONE: IC.READ,
    Verb.FAIL: IC.READ,
    Verb.LAUNCH: IC.LAUNCH,
}


@dataclass(frozen=True, slots=True)
class TargetInfo:
    role: str | None = None
    label: str | None = None
    value: str | None = None
    near: str | None = None
    secure: bool = False


class TargetResolver(Protocol):
    def resolve(self, ref: str) -> TargetInfo | None: ...

    def focused(self) -> TargetInfo | None: ...


class Classifiable(Protocol):
    """Both lang.Command and core.Action fit: classify works on either."""

    @property
    def verb(self) -> Verb: ...

    @property
    def target(self) -> str | None: ...

    @property
    def args(self) -> Mapping[str, str | int]: ...


@dataclass(frozen=True, slots=True)
class Classification:
    intent: IntentClass
    needs_confirm: bool
    reasons: tuple[str, ...]


def _done(intent: IntentClass, reasons: list[str], confirm: bool = False) -> Classification:
    if intent in ALWAYS_CONFIRM:
        confirm = True
        reasons.append(f"always-confirm:{intent.value}")
    return Classification(intent, confirm, tuple(reasons))


def _safe(call: object, *args: object) -> tuple[TargetInfo | None, bool]:
    """Ask the resolver; (target, ok). A resolver that raises or returns junk counts as unknown."""
    try:
        result = call(*args)  # type: ignore[operator]
    except Exception:
        return None, False
    if result is None or isinstance(result, TargetInfo):
        return result, True
    return None, False


def _secure(t: TargetInfo) -> bool:
    return t.secure is True or t.role in SECURE_ROLES


def _words(t: TargetInfo, *, with_value: bool, extra: str = "") -> str:
    parts = [t.label, t.near, t.role, extra] + ([t.value] if with_value else [])
    return normalise(" ".join(p for p in parts if isinstance(p, str)))


def _by_keywords(words: str, reasons: list[str]) -> Classification | None:
    for intent, keywords in TAP_KEYWORDS:
        for word in keywords:
            if has_phrase(words, word):
                return _done(intent, [*reasons, f"keyword:{intent.value}:{word}"])
    return None


def normalise_combo(combo: str) -> frozenset[str] | None:
    """Order-insensitive key set with aliases applied; None if any key name is unknown."""
    keys = frozenset(KEY_ALIASES.get(p, p) for p in combo.lower().split("+") if p)
    known = MODIFIERS | NAMED_KEYS
    if not keys or any(not (k in known or (len(k) == 1 and k.isascii() and k.isalnum())) for k in keys):
        return None
    return keys


def _keys(combo: str, resolver: TargetResolver) -> Classification:
    pressed = normalise_combo(combo)
    if pressed is None:
        return _done(IC.NAVIGATE, ["keys:unknown-key"], confirm=True)
    for intent, combos in KEY_CLASSES:
        if pressed in combos:
            return _done(intent, [f"keys:{intent.value}:{'+'.join(sorted(pressed))}"])
    if len(pressed) == 1 and (key := next(iter(pressed))) in FOCUS_KEYS:
        focused, ok = _safe(resolver.focused)
        if not ok:
            return _done(IC.NAVIGATE if key == "space" else IC.SEND, ["keys:resolver-error"], confirm=True)
        return _focus_key(key, focused)
    return _done(IC.NAVIGATE, ["keys:other"])


def _focus_key(key: str, focused: TargetInfo | None) -> Classification:
    reasons = [f"keys:focus:{key}"]
    if focused is not None and _secure(focused):
        return _done(IC.CREDENTIAL, [*reasons, "secure-target"])
    editable = focused is not None and focused.role in EDITABLE_ROLES
    if key in ("delete", "forwarddelete"):
        return _done(IC.TYPE, reasons) if editable else _done(IC.DELETE, reasons)
    if focused is not None and not editable:
        found = _by_keywords(_words(focused, with_value=True), reasons)
        if found is not None:
            return found
        return _done(IC.NAVIGATE, reasons)
    if key == "return":
        return _done(IC.SEND, reasons)
    return _done(IC.NAVIGATE, [*reasons, "keys:unknown-focus"], confirm=focused is None)


def classify(cmd: Classifiable, resolver: TargetResolver) -> Classification:
    """Classify one action. Pure; never raises, whatever the resolver does."""
    verb = cmd.verb
    if verb in VERB_CLASS:
        return _done(VERB_CLASS[verb], [f"verb:{verb.value}"])
    if verb is Verb.KEYS:
        return _keys(str(cmd.args.get("combo", "")), resolver)
    target, ok = _safe(resolver.resolve, cmd.target) if cmd.target else (None, True)
    unknown = ["unknown-target" if ok else "resolver-error"]
    if target is not None and _secure(target):
        return _done(IC.CREDENTIAL, [f"verb:{verb.value}", "secure-target"])
    if verb is Verb.PUT:
        text = str(cmd.args.get("text", ""))
        reasons = ["newline-in-text"] if "\n" in text else []
        if target is None:
            return _done(IC.TYPE, [*reasons, *unknown], confirm=True)
        words = _words(target, with_value=False)
        for word in CREDENTIAL_WORDS:
            if has_phrase(words, word):
                return _done(IC.CREDENTIAL, [*reasons, f"keyword:credential:{word}"])
        return _done(IC.TYPE, [*reasons, "verb:put"], confirm=bool(reasons))
    item = str(cmd.args.get("item", "")) if verb is Verb.PICK else ""
    if target is None:
        found = _by_keywords(normalise(item), [f"verb:{verb.value}", *unknown]) if item else None
        return found or _done(IC.NAVIGATE, [f"verb:{verb.value}", *unknown], confirm=True)
    found = _by_keywords(_words(target, with_value=True, extra=item), [f"verb:{verb.value}"])
    return found or _done(IC.NAVIGATE, [f"verb:{verb.value}"])
