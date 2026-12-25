"""Intent classification: what an action would do, from the verb, the target and the text (plan.md 4.2).

Never from the model's own claims: a Command carries no intent and comments never reach it (F010). The gate
(F017/F038) calls classify() itself for every action; Action.intent is informational only.

Design (rev 3): consequential classes are found by word-start stems on normalised target text, but the safe
answer is the default. Keys are allowlist-first: only listed safe combos pass without confirmation; any combo
with return confirms as send; anything unlisted confirms. Unknown verbs, unknown or unlabelled targets, labels
in non-Latin scripts the English stems can't read, oversized fields or text, line-break characters in typed
text and resolver failures all set needs_confirm. Known gap: Latin-script non-English labels ("Supprimer",
"Senden") read as plain words; localised sets are proposed. Reasons: rule ids only.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from hc.core.action import IntentClass, Verb
from hc.core.match import FIELD_CAP, has_phrase, normalise
from hc.safety.close import close_combo, close_press
from hc.safety.entry import entry_control, entry_words
from hc.safety.return_press import as_click
from hc.safety.search_return import (
    AMBIGUOUS_RETURN,
    WEB_SEARCH_FLAG,
    ambiguous_return,
    plain_return,
    search_kind,
)

IC = IntentClass
ALWAYS_CONFIRM = frozenset({IC.SEND, IC.DELETE, IC.QUIT, IC.SPEND, IC.CREDENTIAL})
# Word-start stems ("pay" also matches "payment"); a trailing "$" means whole word only ("call", not
# "calendar"). Checked in order: the most consequential class wins.
TAP_STEMS: tuple[tuple[IntentClass, tuple[str, ...]], ...] = (
    (IC.SPEND, ("pay", "buy", "purchas", "checkout", "check out", "order", "subscri", "donat", "transfer",
                "withdraw", "confirm payment")),
    (IC.DELETE, ("delet", "remov", "trash", "bin$", "eras", "discard", "empty", "don't save", "dont save",
                 "uninstall", "clear all", "clear history", "unsend", "overwrit", "reset", "close account",
                 "close my account", "close your account")),
    (IC.SEND, ("send", "resend", "submit", "post", "repl", "publish", "share", "tweet", "forward", "confirm",
               "invit", "call$", "facetime", "upload", "report", "spam")),
    (IC.QUIT, ("quit", "exit", "log out", "logout", "sign out", "shut down", "restart")),
)  # fmt: skip
# F195: "close" is not a quit stem. After the stems, a control named exactly like a tab or window close is the
# close class (hc.safety.close); any other word starting "close" still taps as quit, as before.
CLOSE_WORD = "close"
CREDENTIAL_WORDS = (
    "password", "pass word", "passcode", "passphrase", "pin", "pins", "otp", "one time", "2fa", "mfa",
    "verification code", "security code", "recovery code", "recovery phrase", "seed phrase", "private key",
    "auth code", "authentication code", "access code", "enter code", "code we sent", "cvv", "cvc",
    "card number", "account number", "routing number", "iban", "ssn", "api key", "token", "secret",
)  # fmt: skip
CREDENTIAL_STEMS = frozenset({"password", "passcode", "passphrase", "token", "secret"})  # plurals too
TEXT_MAX = 2000  # the parser's cap; core Actions that skip the parser are held to it here
LINE_BREAKS = frozenset("\n\r\v\f\x1c\x1d\x1e\x85" + chr(0x2028) + chr(0x2029))
MODIFIERS = frozenset({"cmd", "alt", "ctrl", "shift", "fn"})
FUNCTION_KEYS = frozenset(f"f{n}" for n in range(1, 21))
NAMED_KEYS = frozenset({"return", "escape", "tab", "space", "delete", "forwarddelete", "up", "down", "left",
                        "right", "home", "end", "pageup", "pagedown"}) | FUNCTION_KEYS  # fmt: skip
KEY_ALIASES = {"command": "cmd", "meta": "cmd", "option": "alt", "opt": "alt", "control": "ctrl",
               "esc": "escape", "enter": "return", "backspace": "delete", "del": "forwarddelete"}  # fmt: skip
NAV_KEYS = frozenset({"up", "down", "left", "right", "home", "end", "pageup", "pagedown", "tab", "escape"})
CMD_NAV_KEYS = frozenset({"up", "left", "right", "tab", "escape"})  # cmd+down opens the selection in Finder
# select all, copy, find, find next, location, minimise, new, tab, undo
SAFE_CMD_LETTERS = frozenset("acfglmntz")
EDITABLE_ROLES = frozenset({"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"})
PRESSABLE_ROLES = frozenset({"AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuItem",
                             "AXMenuButton", "AXLink", "AXDisclosureTriangle"})  # fmt: skip
SECURE_ROLES = frozenset({"AXSecureTextField"})
PLACEHOLDER_LABELS = frozenset({"button", "icon", "image", "img", "svg", "graphic", "unlabeled",
                                "unlabelled"})  # fmt: skip
SYMBOL_NAME = re.compile(r"[a-z0-9]+(?:\.[a-z0-9]+)+")
VERB_CLASS = {
    Verb.SCROLL: IC.NAVIGATE, Verb.FIND: IC.READ, Verb.LOOK: IC.READ, Verb.WAIT: IC.READ, Verb.ASK: IC.READ,
    Verb.SAY: IC.READ, Verb.DONE: IC.READ, Verb.FAIL: IC.READ, Verb.LAUNCH: IC.LAUNCH,
    Verb.BRING_FORWARD: IC.FOCUS_CHANGE, Verb.FILE: IC.NAVIGATE, Verb.INTEGRATION: IC.NAVIGATE,  # ADR 0079/85
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class TargetInfo:
    role: str | None = None
    label: str | None = None
    value: str | None = None
    near: str | None = None
    secure: bool = False
    # F137: the row's modal container ("none", "sheet", "dialog", "popover") or "consent" (a page with a
    # consent cue). Every resolver must set it; None (unset) is treated as modal, so it only over-asks.
    context: str | None = None
    # F186: the raw AX subrole (a valid role string, else None) and whether the element is under an
    # AXWebArea (None: unknown). Only hc.safety.search_return decides on them; None always means send.
    subrole: str | None = None
    in_web: bool | None = None
    # F186 Rev 3: the element's window has a default button (Return fires it first); None: unknown.
    window_default_button: bool | None = None
    # ADR 0072: search landmark, toolbar, autocompletes (None: unknown); only search_return decides on them
    in_search: bool | None = None
    in_toolbar: bool | None = None
    autocomplete: bool | None = None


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
    facts = (t.in_web, t.window_default_button, t.in_search, t.in_toolbar, t.autocomplete)
    if not all(f is None or type(f) is bool for f in facts):
        return False
    return all(
        x is None or isinstance(x, str) for x in (t.role, t.label, t.value, t.near, t.context, t.subrole)
    )


def _ask(resolver: Any, method: str, *args: object) -> tuple[TargetInfo | None, bool]:
    """Ask the resolver; (target, ok). A missing method, an exception or malformed data counts as unknown."""
    try:
        result = getattr(resolver, method)(*args)
    except Exception:
        return None, False
    if result is None:
        return None, True
    return (result, True) if _valid(result) else (None, False)


def _secure(t: TargetInfo) -> bool:
    return bool(t.secure) or t.role in SECURE_ROLES


def is_secure(t: TargetInfo) -> bool:
    """The one secureness test (secure flag or secure role), shared with hard-deny (F018)."""
    return _secure(t)


def lookup(resolver: Any, method: str, *args: object) -> tuple[TargetInfo | None, bool]:
    """Public form of the resolver call: (target, ok); errors and malformed data are (None, False)."""
    return _ask(resolver, method, *args)


def _words(t: TargetInfo, *, with_value: bool, extra: str = "") -> tuple[str, bool]:
    """(normalised text, oversized). Each field is capped before normalising."""
    parts = [t.label, t.near, t.role, extra] + ([t.value] if with_value else [])
    fields = [p for p in parts if p]
    oversized = any(len(p) > FIELD_CAP for p in fields)
    return normalise(" ".join(p[:FIELD_CAP] for p in fields)), oversized


def is_named(t: TargetInfo, item: str = "") -> bool:
    """Whether the control's own label (or the picked item) names it; near text (filled in for unlabelled
    controls) and values don't. Shared with the name floor (F039), which reads `near` only when False."""
    text = normalise(" ".join(p[:FIELD_CAP] for p in (t.label, item) if p)).strip()
    if text in PLACEHOLDER_LABELS or SYMBOL_NAME.fullmatch(text):
        return False  # "Button", "icon", or an SF Symbol name like "paperplane.fill"
    return sum(c.isalnum() for c in text) >= 2  # "x" or a lone glyph doesn't say what a button does


def _unreadable(words: str) -> bool:
    """Letters our English stems can't read (another script)."""
    return any(c.isalpha() and not c.isascii() for c in words)


def _stems(words: str, reasons: list[str], spend_words: str | None = None) -> Classification | None:
    for intent, stems in TAP_STEMS:
        text = spend_words if spend_words is not None and intent is IC.SPEND else words
        for stem in stems:
            whole = stem.endswith("$")
            if has_phrase(text, stem.rstrip("$"), prefix=not whole):
                word = stem.rstrip("$").replace(" ", "_")
                return _done(intent, [*reasons, f"keyword:{intent.value}:{word}"])
    return None


def _close(target: TargetInfo, item: str, words: str, reasons: list[str]) -> Classification | None:
    """F195, after the one-tap stems: a tab or window close just runs; other "close" wording is quit."""
    why = close_press(target, item)
    if why is not None:
        return _done(IC.CLOSE, [*reasons, why])
    if has_phrase(words, CLOSE_WORD, prefix=True):
        return _done(IC.QUIT, [*reasons, f"keyword:{IC.QUIT.value}:{CLOSE_WORD}"])
    return None


def normalise_combo(combo: str) -> frozenset[str] | None:
    """Order-insensitive key set with aliases applied; None if any key name is unknown."""
    keys = frozenset(KEY_ALIASES.get(p, p) for p in combo.lower().split("+") if p)
    known = MODIFIERS | NAMED_KEYS
    if not keys or any(not (k in known or (len(k) == 1 and k.isascii() and k.isalnum())) for k in keys):
        return None
    return keys


PRESS_KEYS = "keys:press:"  # reason prefix: a key that presses the focused control (space)
TYPE_KEYS = "keys:type:"  # reason prefix: a key that types into or edits the focused field
DELETE_KEYS = "keys:delete:"  # reason prefix: a key that deletes (text or items)


def _field_flags(target: TargetInfo) -> tuple[str | None, list[str]]:
    """Checks for typing into a field, by put or by keys: (credential word or None, reasons to confirm)."""
    words, oversized = _words(target, with_value=False)
    for word in CREDENTIAL_WORDS:
        if has_phrase(words, word, prefix=word in CREDENTIAL_STEMS):
            return word, []
    flags = [] if (target.label or target.near) else ["unlabelled-field"]
    if oversized:
        flags.append("oversized-field")
    elif _unreadable(words):
        flags.append("unknown-language")
    return None, flags


def _type_keys(focused: TargetInfo, tag: str) -> Classification:
    credential, flags = _field_flags(focused)
    if credential is not None:
        word = credential.replace(" ", "_")
        return _done(IC.CREDENTIAL, [f"{TYPE_KEYS}{tag}", f"keyword:credential:{word}"])
    return _done(IC.TYPE, [f"{TYPE_KEYS}{tag}", *flags], confirm=bool(flags))


def _editable_focus(resolver: Any) -> bool:
    focused, ok = _ask(resolver, "focused")
    return ok and focused is not None and not _secure(focused) and focused.role in EDITABLE_ROLES


def _search_return(combo: str, resolver: Any, bundle_id: object) -> Classification | None:
    """F186: a plain Return in a search field or a pinned address bar is navigate (one focus read). Flags that
    still ask: an in-page field (R2-2), letters the English sets can't read, an oversized label."""
    focus, ok = _ask(resolver, "focused")
    kind = search_kind(combo, focus, ok, bundle_id)
    if kind is None and ambiguous_return(combo, focus, ok, bundle_id):  # ADR 0072: the decisions model judges
        return _done(IC.SEND, ["keys:send:return", AMBIGUOUS_RETURN])
    if kind is None or focus is None:
        return None
    flags = [WEB_SEARCH_FLAG] if focus.in_web is True else []
    words, oversized = _words(focus, with_value=False)
    if oversized:
        flags.append("oversized-field")
    elif _unreadable(words):
        flags.append("unknown-language")
    return _done(IC.NAVIGATE, [kind, *flags], confirm=bool(flags))


def _keys(combo: str, resolver: Any, bundle_id: object = None) -> Classification:
    if plain_return(combo):
        found = _search_return(combo, resolver, bundle_id) or as_click(*_ask(resolver, "focused"), _press)
        if found is not None:  # a search Return navigates; a Return on a focused link is a click on it
            return found
    pressed = normalise_combo(combo)
    if pressed is None:
        return _done(IC.NAVIGATE, ["keys:unknown-key"], confirm=True)
    mods, main = pressed & MODIFIERS, pressed - MODIFIERS
    if len(main) != 1:
        return _done(IC.NAVIGATE, ["keys:odd-combo"], confirm=True)
    key, tag = next(iter(main)), "+".join(sorted(pressed))
    if key == "return":  # Return presses the default button, whatever has focus
        return _done(IC.SEND, [f"keys:send:{tag}"])
    if close_combo(mods, key):  # F195: cmd+w, cmd+shift+w, cmd+alt+w close a tab or window
        return _done(IC.CLOSE, [f"keys:close:{tag}"])
    if "cmd" in mods and (key in ("q", "w") or (key == "escape" and "alt" in mods)):
        return _done(IC.QUIT, [f"keys:quit:{tag}"])
    if key in ("delete", "forwarddelete"):
        if mods <= {"alt", "ctrl"} and _editable_focus(resolver):  # plain or word-delete while typing
            return _done(IC.TYPE, [f"{TYPE_KEYS}{tag}"])
        return _done(IC.DELETE, [f"{DELETE_KEYS}{tag}"])
    if mods == {"cmd", "shift"} and key == "d":  # Mail: Send
        return _done(IC.SEND, [f"keys:send:{tag}"])
    if "cmd" in mods and key in ("d", "x"):
        return _done(IC.DELETE, [f"{DELETE_KEYS}{tag}"])
    if mods == {"cmd"} and key == "v":
        focused, ok = _ask(resolver, "focused")  # one read: the element checked is the one classified
        if ok and focused is not None and not _secure(focused) and focused.role in EDITABLE_ROLES:
            return _type_keys(focused, tag)  # pasting is typing: same field checks as put
        return _done(IC.TYPE, [f"{TYPE_KEYS}{tag}"], confirm=True)
    if key in FUNCTION_KEYS:  # function keys are app and system shortcuts
        return _done(IC.NAVIGATE, [f"keys:function:{tag}"], confirm=True)
    if key in NAV_KEYS and ("cmd" not in mods or key in CMD_NAV_KEYS):
        return _done(IC.NAVIGATE, [f"keys:navigate:{tag}"])
    if mods <= {"cmd", "shift"} and "cmd" in mods and key in SAFE_CMD_LETTERS:
        return _done(IC.NAVIGATE, [f"keys:safe:{tag}"])
    if not mods & {"cmd", "ctrl", "alt"}:
        return _plain_key(key, tag, resolver)
    return _done(IC.NAVIGATE, [f"keys:unlisted:{tag}"], confirm=True)


def _plain_key(key: str, tag: str, resolver: Any) -> Classification:
    """A printable or space key with no command modifier: typing into a text field, else a shortcut."""
    focused, ok = _ask(resolver, "focused")
    if not ok:
        return _done(IC.NAVIGATE, [f"keys:{tag}", "resolver-error"], confirm=True)
    if focused is not None and _secure(focused):
        return _done(IC.CREDENTIAL, [f"keys:{tag}", "secure-target"])
    if focused is not None and focused.role in EDITABLE_ROLES:
        return _type_keys(focused, tag)
    if key == "space" and focused is not None and focused.role in PRESSABLE_ROLES:
        words, oversized = _words(focused, with_value=True)
        found = _stems(words, [f"{PRESS_KEYS}{tag}"]) or _close(focused, "", words, [f"{PRESS_KEYS}{tag}"])
        if found is not None:
            return found
        if not is_named(focused):
            return _done(IC.NAVIGATE, [f"{PRESS_KEYS}{tag}", "unlabelled-target"], confirm=True)
        return _done(IC.NAVIGATE, [f"{PRESS_KEYS}{tag}"], confirm=oversized or _unreadable(words))
    return _done(IC.NAVIGATE, [f"keys:shortcut:{tag}"], confirm=True)  # app shortcuts can delete or report


def _put(text: str, too_long: bool, target: TargetInfo | None, ok: bool) -> Classification:
    reasons = ["newline-in-text"] if any(c in LINE_BREAKS for c in text) else []
    if too_long:
        reasons.append("oversized-text")
    if target is None:
        return _done(IC.TYPE, [*reasons, "unknown-target" if ok else "resolver-error"], confirm=True)
    if _secure(target):
        return _done(IC.CREDENTIAL, [*reasons, "secure-target"])
    credential, flags = _field_flags(target)
    if credential is not None:
        return _done(IC.CREDENTIAL, [*reasons, f"keyword:credential:{credential.replace(' ', '_')}"])
    reasons += flags
    return _done(IC.TYPE, [*reasons, "verb:put"], confirm=bool(reasons))


def _press(verb: Verb, item: str, target: TargetInfo | None, ok: bool) -> Classification:
    base = [f"verb:{verb.value}"]
    if target is not None and _secure(target):
        return _done(IC.CREDENTIAL, [*base, "secure-target"])
    if target is None:
        why = "unknown-target" if ok else "resolver-error"
        found = _stems(normalise(item), [*base, why]) if item else None
        return found or _done(IC.NAVIGATE, [*base, why], confirm=True)
    words, oversized = _words(target, with_value=True, extra=item)
    spend = entry_words(target, item) if entry_control(target) else None  # human 2026-12-26: fills in
    found = _stems(words, base, spend) or _close(target, item, words, base)  # near text, values may raise it
    if found is not None:
        return found
    if not is_named(target, item):  # icon-only control: we can't tell what it does
        return _done(IC.NAVIGATE, [*base, "unlabelled-target"], confirm=True)
    if _unreadable(words):
        return _done(IC.NAVIGATE, [*base, "unknown-language"], confirm=True)
    return _done(IC.NAVIGATE, [*base, *(["oversized-field"] if oversized else [])], confirm=oversized)


def _bundle(cmd: object) -> object:  # the action's app bundle id; None without one (lang.Command)
    try:
        return getattr(getattr(cmd, "app", None), "bundle_id", None)
    except Exception:
        return None


def classify(cmd: Classifiable, resolver: TargetResolver) -> Classification:
    """Classify one action. Pure; never raises, whatever the action or the resolver holds."""
    try:
        verb = Verb(cmd.verb)
        ref, args = cmd.target, cmd.args
        combo, full_text, item = (str(args.get(k, "")) for k in ("combo", "text", "item"))
    except Exception:
        return _done(IC.NAVIGATE, ["unknown-verb"], confirm=True)
    if verb in VERB_CLASS:
        return _done(VERB_CLASS[verb], [f"verb:{verb.value}"])
    if verb is Verb.KEYS:
        if len(combo) > 200:
            return _done(IC.NAVIGATE, ["keys:oversized"], confirm=True)
        return _keys(combo, resolver, _bundle(cmd))
    target, ok = _ask(resolver, "resolve", ref) if isinstance(ref, str) and ref else (None, ref is None)
    if verb is Verb.PUT:
        return _put(full_text[: TEXT_MAX + 1], len(full_text) > TEXT_MAX, target, ok)
    if verb is Verb.PICK and len(item) > FIELD_CAP:
        return _done(IC.NAVIGATE, ["verb:pick", "oversized-field"], confirm=True)
    if verb in (Verb.TAP, Verb.PICK):
        return _press(verb, item if verb is Verb.PICK else "", target, ok)
    return _done(IC.NAVIGATE, ["unknown-verb"], confirm=True)
