"""Intent classification: what an action would do, from the verb, the target and the text (plan.md 4.2).

Never from the model's own claims: a Command carries no intent and comments never reach it (F010). The gate
(F017/F038) calls classify() itself for every action; Action.intent is informational only.

Design (rev 3): consequential classes are found by word-stem keywords on normalised target text, but the
safe answer is the default. Keys are allowlist-first: only listed safe combos pass without confirmation;
any combo with return confirms as send; anything unlisted confirms. Unknown verbs, unknown or unlabelled
targets, labels in non-Latin scripts the English keyword sets can't read, oversized fields, line-break
characters in typed text and resolver failures all set needs_confirm. Known gap: Latin-script non-English
labels ("Supprimer", "Senden") read as plain words; localised keyword sets are a proposed feature.
Reasons carry rule ids and our own keywords only.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from hc.core.action import IntentClass, Verb
from hc.core.match import FIELD_CAP, has_phrase, normalise

IC = IntentClass
ALWAYS_CONFIRM = frozenset({IC.SEND, IC.DELETE, IC.QUIT, IC.SPEND, IC.CREDENTIAL})
# Word-start stems: "pay" also matches "payment". Checked in order: the most consequential class wins.
TAP_STEMS: tuple[tuple[IntentClass, tuple[str, ...]], ...] = (
    (
        IC.SPEND,
        (
            "pay",
            "buy",
            "purchas",
            "checkout",
            "check out",
            "order",
            "subscri",
            "donat",
            "transfer",
            "withdraw",
            "confirm payment",
        ),
    ),
    (
        IC.DELETE,
        (
            "delet",
            "remov",
            "trash",
            "bin",
            "eras",
            "discard",
            "empty",
            "don't save",
            "dont save",
            "uninstall",
            "clear all",
            "clear history",
        ),
    ),
    (
        IC.SEND,
        ("send", "resend", "submit", "post", "repl", "publish", "share", "tweet", "forward", "confirm"),
    ),
    (IC.QUIT, ("quit", "exit", "log out", "logout", "sign out", "shut down", "restart", "close")),
)
CREDENTIAL_WORDS = (
    "password",
    "pass word",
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
    "enter code",
    "code we sent",
    "cvv",
    "cvc",
    "card number",
    "account number",
    "routing number",
    "iban",
    "ssn",
    "api key",
    "token",
    "secret",
)
LINE_BREAKS = frozenset("\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")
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
NAV_KEYS = frozenset({"up", "down", "left", "right", "home", "end", "pageup", "pagedown", "tab", "escape"})
SAFE_CMD_LETTERS = frozenset(
    "acfglmntz"
)  # select all, copy, find, find next, location, minimise, new, tab, undo
EDITABLE_ROLES = frozenset({"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"})
PRESSABLE_ROLES = frozenset(
    {
        "AXButton",
        "AXCheckBox",
        "AXRadioButton",
        "AXPopUpButton",
        "AXMenuItem",
        "AXMenuButton",
        "AXLink",
        "AXDisclosureTriangle",
    }
)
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


def _valid(t: object) -> bool:
    if not isinstance(t, TargetInfo):
        return False
    texts = (t.role, t.label, t.value, t.near)
    return all(x is None or isinstance(x, str) for x in texts)


def _ask(call: Any, *args: object) -> tuple[TargetInfo | None, bool]:
    """Ask the resolver; (target, ok). Raising, junk or malformed TargetInfo counts as unknown (ok=False)."""
    try:
        result = call(*args)
    except Exception:
        return None, False
    if result is None:
        return None, True
    return (result, True) if _valid(result) else (None, False)


def _secure(t: TargetInfo) -> bool:
    return bool(t.secure) or t.role in SECURE_ROLES


def _words(t: TargetInfo, *, with_value: bool, extra: str = "") -> tuple[str, bool]:
    """(normalised text, oversized). Each field is capped before normalising."""
    parts = [t.label, t.near, t.role, extra] + ([t.value] if with_value else [])
    fields = [p for p in parts if p]
    oversized = any(len(p) > FIELD_CAP for p in fields)
    return normalise(" ".join(p[:FIELD_CAP] for p in fields)), oversized


def _unreadable(words: str) -> bool:
    """Letters our English keyword sets can't read (another script or language)."""
    return any(c.isalpha() and not c.isascii() for c in words)


def _stems(words: str, reasons: list[str], extra_confirm: bool) -> Classification | None:
    for intent, stems in TAP_STEMS:
        for stem in stems:
            if has_phrase(words, stem, prefix=True):
                return _done(intent, [*reasons, f"keyword:{intent.value}:{stem}"])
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
    mods, main = pressed & MODIFIERS, pressed - MODIFIERS
    if len(main) != 1:
        return _done(IC.NAVIGATE, ["keys:odd-combo"], confirm=True)
    key = next(iter(main))
    tag = "+".join(sorted(pressed))
    if key == "return":  # Return presses the default button, whatever has focus
        return _done(IC.SEND, [f"keys:send:{tag}"])
    if "cmd" in mods and (key in ("q", "w") or (key == "escape" and "alt" in mods)):
        return _done(IC.QUIT, [f"keys:quit:{tag}"])
    if key in ("delete", "forwarddelete"):
        return _delete_key(mods, tag, resolver)
    if mods == {"cmd", "shift"} and key == "d":  # Mail: Send
        return _done(IC.SEND, [f"keys:send:{tag}"])
    if "cmd" in mods and key in ("d", "x"):
        return _done(IC.DELETE, [f"keys:delete:{tag}"])
    if mods == {"cmd"} and key == "v":
        return _done(IC.TYPE, [f"keys:type:{tag}"], confirm=False)
    if key in NAV_KEYS and not ({"cmd", "alt"} <= mods and key == "escape"):
        return _done(IC.NAVIGATE, [f"keys:navigate:{tag}"])
    if mods <= {"cmd", "shift"} and "cmd" in mods and key in SAFE_CMD_LETTERS:
        return _done(IC.NAVIGATE, [f"keys:safe:{tag}"])
    if not mods & {"cmd", "ctrl", "alt"}:
        return _plain_key(key, tag, resolver)
    return _done(IC.NAVIGATE, [f"keys:unlisted:{tag}"], confirm=True)


def _delete_key(mods: frozenset[str], tag: str, resolver: TargetResolver) -> Classification:
    if mods <= {"alt", "ctrl"}:  # plain or word-delete: typing if a text field has focus
        focused, ok = _ask(resolver.focused)
        if ok and focused is not None and not _secure(focused) and focused.role in EDITABLE_ROLES:
            return _done(IC.TYPE, [f"keys:type:{tag}"])
    return _done(IC.DELETE, [f"keys:delete:{tag}"])


def _plain_key(key: str, tag: str, resolver: TargetResolver) -> Classification:
    """A printable or space key with no command modifier: typing into a text field, else a shortcut."""
    focused, ok = _ask(resolver.focused)
    if not ok:
        return _done(IC.NAVIGATE, [f"keys:{tag}", "resolver-error"], confirm=True)
    if focused is not None and _secure(focused):
        return _done(IC.CREDENTIAL, [f"keys:{tag}", "secure-target"])
    if focused is not None and focused.role in EDITABLE_ROLES:
        return _done(IC.TYPE, [f"keys:type:{tag}"])
    if key == "space" and focused is not None and focused.role in PRESSABLE_ROLES:
        words, oversized = _words(focused, with_value=True)
        found = _stems(words, [f"keys:press:{tag}"], oversized)
        if found is not None:
            return found
        confirm = oversized or _unreadable(words)
        return _done(IC.NAVIGATE, [f"keys:press:{tag}"], confirm=confirm)
    return _done(IC.NAVIGATE, [f"keys:shortcut:{tag}"], confirm=True)  # app shortcuts can delete or report


def _put(cmd: Classifiable, target: TargetInfo | None, ok: bool) -> Classification:
    text = str(cmd.args.get("text", ""))
    reasons = ["newline-in-text"] if any(c in LINE_BREAKS for c in text) else []
    if target is None:
        return _done(IC.TYPE, [*reasons, "unknown-target" if ok else "resolver-error"], confirm=True)
    if _secure(target):
        return _done(IC.CREDENTIAL, [*reasons, "secure-target"])
    words, oversized = _words(target, with_value=False)
    for word in CREDENTIAL_WORDS:
        if has_phrase(words, word):
            return _done(IC.CREDENTIAL, [*reasons, f"keyword:credential:{word}"])
    if not (target.label or target.near):
        reasons.append("unlabelled-field")
    if oversized:
        reasons.append("oversized-field")
    return _done(IC.TYPE, [*reasons, "verb:put"], confirm=bool(reasons))


def _press(cmd: Classifiable, verb: Verb, target: TargetInfo | None, ok: bool) -> Classification:
    item = str(cmd.args.get("item", ""))[:FIELD_CAP] if verb is Verb.PICK else ""
    base = [f"verb:{verb.value}"]
    if target is not None and _secure(target):
        return _done(IC.CREDENTIAL, [*base, "secure-target"])
    if target is None:
        words = normalise(item) if item else ""
        found = _stems(words, [*base, "unknown-target" if ok else "resolver-error"], True) if words else None
        return found or _done(
            IC.NAVIGATE, [*base, "unknown-target" if ok else "resolver-error"], confirm=True
        )
    words, oversized = _words(target, with_value=True, extra=item)
    found = _stems(words, base, oversized)
    if found is not None:
        return found
    if _unreadable(words):
        return _done(IC.NAVIGATE, [*base, "unknown-language"], confirm=True)
    return _done(IC.NAVIGATE, [*base, *(["oversized-field"] if oversized else [])], confirm=oversized)


def classify(cmd: Classifiable, resolver: TargetResolver) -> Classification:
    """Classify one action. Pure; never raises, whatever the action or the resolver holds."""
    try:
        verb = Verb(cmd.verb)
    except ValueError, TypeError:
        return _done(IC.NAVIGATE, ["unknown-verb"], confirm=True)
    if verb in VERB_CLASS:
        return _done(VERB_CLASS[verb], [f"verb:{verb.value}"])
    if verb is Verb.KEYS:
        return _keys(str(cmd.args.get("combo", "")), resolver)
    ref = cmd.target
    target, ok = _ask(resolver.resolve, ref) if isinstance(ref, str) and ref else (None, ref is None)
    if verb is Verb.PUT:
        return _put(cmd, target, ok)
    if verb in (Verb.TAP, Verb.PICK):
        return _press(cmd, verb, target, ok)
    return _done(IC.NAVIGATE, ["unknown-verb"], confirm=True)
