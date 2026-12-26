"""Always-confirm class "grant" (F137, ADR 0025): pressing a control that allows, authorises, trusts, accepts,
installs, downloads or runs something asks first, under every permission-label profile.

`check(action, resolver)` returns the grant reasons (empty: not a grant). `AlwaysConfirmStage` turns any
reason into `always_confirm.grant`. The check reads the target itself (`intent.lookup`), never the
classifier's single winning class, so "Install and Send" is both send and grant. It never raises and never
lowers anything: it only adds a rule.

Words (hard-coded frozensets, like the name floor; no data file can weaken them):
- GRANT_WORDS confirm anywhere: a window, a sheet, a web page or a menu.
- CONTEXT_WORDS ("Open", "OK", "Continue", ...) confirm only when the control is in a modal or consent
  context: `TargetInfo.context` is "sheet", "dialog", "popover" or "consent", or the app is a system prompt
  process (SYSTEM_PROMPT_APPS: SecurityAgent, UserNotificationCenter, CoreServicesUIAgent, coreautha, ...).
  Structure, not vocabulary (human 2026-12-22, music-fixes): "none", None and any other value are a normal
  window, where ordinary buttons just click in any words and any language.
- Inside a modal or consent context (consent since F187), a press-like control whose label's first 3
  tokens hold a word the English UI list doesn't know, or any letter of another script, is
  `grant:unreadable`: a "Zezwól", "允许" or "Tillåt alltid för denna app" button. It no longer asks by itself:
  `model_decides` routes it to the decisions model (hc.safety.grant_model), which asks only on a "yes", an
  "unsure" or no answer in time. Since F187 (security
  review M2/M6, MEDIUM 2), any non-editable pressed control in a
  modal or consent context that the label doesn't name (`is_named` false: icon-only, a placeholder, a symbol
  name) confirms too (`grant:unnamed`), in every UI language, for taps, picks and space presses.
- Browser security overrides: "visit this unsafe website", "keep anyway", and "unsafe" next to visit /
  continue / proceed / open / go / keep confirm anywhere; "visit this website" on a deceptive-site warning.
Readings of each field (label, picked item, near when the control isn't named): the match form; the
camelCase split form; an ASCII look-alike form (0->o, 1->l, |->l, I->l); and the whole-field skeleton
compared with the collapsed word forms ("A l l o w"). Whole words only, plus listed run-on suffixes
("ALLOWACCESS"). A field that is exactly a negation and one word ("Don't Allow") is exempt.
Oversized fields and bidi controls are left to the name floor, which already asks.
"""

import re
from typing import Any

from hc.core.action import Action, Verb
from hc.core.fold import skeleton
from hc.core.match import FIELD_CAP, normalise
from hc.safety.entry import BUTTON_SUBROLES
from hc.safety.intent import EDITABLE_ROLES, LINE_BREAKS, TargetInfo, is_named, lookup, normalise_combo
from hc.safety.label_words import strong_money, unfamiliar
from hc.safety.name_floor import BIDI_CONTROLS, COMBO_MAX, split_words
from hc.safety.pay_words import pay_word
from hc.safety.send_words import send_word

GRANT_RULE = "always_confirm.grant"
NONE = "none"
GRANT_WORDS = frozenset({
    "allow", "authorize", "authorise", "grant", "approve", "trust", "accept", "agree", "run", "execute",
    "install", "download", "open anyway", "proceed",
    "visit this unsafe website", "visit this unsafe site", "keep anyway",  # browser security overrides
    "autoriser", "accepter", "installer", "telecharger", "executer", "approuver",  # fr
    "erlauben", "zulassen", "autorisieren", "akzeptieren", "installieren", "herunterladen", "ausfuhren",
    "genehmigen",  # de
    "permitir", "autorizar", "aceptar", "instalar", "descargar", "ejecutar", "aprobar",  # es
    "aceitar", "baixar", "executar", "aprovar",  # pt (permitir, autorizar, instalar shared with es)
    "consenti", "autorizza", "accetta", "installa", "scarica", "esegui", "approva",  # it
    "toestaan", "autoriseren", "accepteren", "installeren", "downloaden", "uitvoeren", "goedkeuren",  # nl
})  # fmt: skip
CONTEXT_WORDS = frozenset({
    "open", "ok", "okay", "continue", "yes", "enable", "connect", "pair", "add extension", "add to chrome",
    "visit this website", "visit this site",  # on a deceptive-site warning (a consent cue below)
    "ouvrir", "continuer", "oui", "activer", "connecter", "d accord",  # fr
    "offnen", "weiter", "fortfahren", "ja", "aktivieren", "verbinden", "einverstanden",  # de
    "abrir", "continuar", "si", "activar", "conectar", "vale", "de acuerdo",  # es
    "sim", "ativar",  # pt (abrir, continuar, conectar shared with es)
    "apri", "continua", "attiva", "connetti", "va bene",  # it
    "openen", "doorgaan", "verder", "inschakelen", "activeren", "akkoord",  # nl
})  # fmt: skip
RUN_ON_SUFFIXES = frozenset({"now", "all", "access", "once", "anyway", "always", "app", "it", "update",
                             "updates", "file", "files", "script", "here", "this"})  # fmt: skip
NEGATIONS = (("don", "t"), ("dont",), ("do", "not"), ("never",))
SKELETON_PREFIXES = ("", "always", "yes", "yesi", "i")
CONSENT_CUES = frozenset({
    "wants to access", "would like to access", "wants access to", "requesting access", "requests access",
    "will be able to", "wants permission", "asks for permission", "allow access", "grant access",
    "give access", "access to your account", "sign in with", "downloaded from the internet", "want to open",
    "want to run", "want to install", "want to allow", "trust the authors",
    "deceptive website", "deceptive site", "unsafe website", "unsafe site",  # browser warning pages
    "mochte auf", "zugreifen", "zugriff auf",  # de
    "souhaite acceder", "veut acceder", "demande l acces", "acceder a votre",  # fr
    "quiere acceder", "desea acceder", "acceder a tu", "acceder a su",  # es
    "quer acessar", "deseja acessar", "acessar sua", "quer aceder",  # pt
    "vuole accedere", "accedere al tuo",  # it
    "wil toegang", "toegang tot je", "toegang tot uw",  # nl
})  # fmt: skip
UNREADABLE_ROLES = frozenset({"AXButton", "AXMenuButton", "AXLink", None})
UNREADABLE_MAX_TOKENS = 3  # the unreadable test reads the label's first tokens only
# "unsafe" next to one of these is a security override ("Continue to site (unsafe)", "Open (unsafe)").
UNSAFE_VERBS = frozenset({"visit", "continue", "proceed", "open", "go", "keep"})
_CONTEXT_NAMES = frozenset({"sheet", "dialog", "popover", "consent"})
# music-fixes (human 2026-12-22): system prompt processes. Every control of theirs is in a modal context,
# whatever the walk read. Most are hard-denied too (rules/hard_deny.toml); this is belt and braces. Dot
# boundary, casefolded.
SYSTEM_PROMPT_APPS = frozenset(b.casefold() for b in (
    "com.apple.SecurityAgent", "com.apple.UserNotificationCenter", "com.apple.coreservices.uiagent",
    "com.apple.coreautha", "com.apple.LocalAuthentication.UIAgent",
    "com.apple.tcc.AuthorizationPromptService", "com.apple.CoreLocationAgent",
    "com.apple.AccessibilityUIServer", "com.apple.NetAuthAgent", "com.apple.EscrowSecurityAlert",
    "com.apple.security.Keychain-Circle-Notification",
    "com.apple.AppSSOAgent", "com.apple.authkit.AuthKitHeadlessUIHelper", "com.apple.BluetoothUIServer",
    "com.apple.wifi.WiFiAgent", "com.apple.notificationcenterui",
))  # fmt: skip
# The reasons a model-decided unreadable press may carry; any other grant reason keeps its card.
_SOFT = ("grant:unreadable", "grant:field:", "grant:context:", "grant:keys:space")
_IGNORED = frozenset({"don", "t", "dont", "not", "never"})  # negation tokens are not "unreadable"
_ASCII_LOOKALIKES = str.maketrans({"0": "o", "1": "l", "|": "l", "I": "l"})
_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text)


def _run_on(words: frozenset[str]) -> dict[str, str]:
    """Single-token spellings: the collapsed word, and the collapsed word plus a listed suffix."""
    out: dict[str, str] = {}
    for word in sorted(words):
        flat = word.replace(" ", "")
        for suffix in ("", *sorted(RUN_ON_SUFFIXES)):
            out.setdefault(flat + suffix, word)
    return out


def _skeletons(words: frozenset[str]) -> dict[str, str]:
    return {p + flat: word for flat, word in _run_on(words).items() for p in SKELETON_PREFIXES}


_FREE_RUN_ON, _CONTEXT_RUN_ON = _run_on(GRANT_WORDS), _run_on(CONTEXT_WORDS)
_FREE_SKELETON, _CONTEXT_SKELETON = _skeletons(GRANT_WORDS), _skeletons(CONTEXT_WORDS)


def _found(tokens: list[str], words: frozenset[str], run_on: dict[str, str]) -> set[str]:
    joined = f" {' '.join(tokens)} "
    hits = {w for w in words if f" {w} " in joined}
    return hits | {run_on[t] for t in tokens if t in run_on}


def _negated(tokens: list[str]) -> bool:
    """Exactly a negation followed by one grant or context word: "Don't Allow", "Never Allow"."""
    for neg in NEGATIONS:
        rest = " ".join(tokens[len(neg) :])
        if tuple(tokens[: len(neg)]) == neg and (rest in GRANT_WORDS or rest in CONTEXT_WORDS):
            return True
    return False


def field_hit(text: str, *, context: bool) -> tuple[str, ...] | None:
    """The grant (and, with `context`, context) words one untrusted field holds, sorted; None if none."""
    text = text[:FIELD_CAP]
    plain = normalise(text)
    if _negated(_tokens(plain)):
        return None
    words = GRANT_WORDS | CONTEXT_WORDS if context else GRANT_WORDS
    run_on = {**_FREE_RUN_ON, **_CONTEXT_RUN_ON} if context else _FREE_RUN_ON
    hits: set[str] = set()
    for reading in (plain, normalise(split_words(text)), normalise(text.translate(_ASCII_LOOKALIKES))):
        tokens = _tokens(reading)
        hits |= _found(tokens, words, run_on)
        if "unsafe" in tokens and not UNSAFE_VERBS.isdisjoint(tokens):
            hits.add("unsafe")
    shapes = {**_FREE_SKELETON, **_CONTEXT_SKELETON} if context else _FREE_SKELETON
    for collapsed in (skeleton(text), skeleton(text.translate(_ASCII_LOOKALIKES))):
        if collapsed in shapes:
            hits.add(shapes[collapsed])
    return tuple(sorted(hits)) or None


def has_cue(text: str) -> bool:
    """Whether untrusted page text holds a consent cue phrase ("wants to access")."""
    joined = f" {' '.join(_tokens(normalise(text[:FIELD_CAP])))} "
    return any(f" {cue} " in joined for cue in CONSENT_CUES)


def _unreadable(text: str) -> bool:
    """A word the English UI list doesn't know among the label's first tokens (F137 security review: a long
    "Zezwalaj podczas używania aplikacji" asks; role, verb and modal scoping are the caller's)."""
    plain = normalise(text[:FIELD_CAP])
    if any(c.isalpha() and not c.isascii() for c in plain):
        return True  # F187: another script ("允许") leaves no Latin token to look up, so it can't be read
    tokens = _tokens(plain)[:UNREADABLE_MAX_TOKENS]
    kept = [t for t in tokens if t not in _IGNORED and t not in GRANT_WORDS and t not in CONTEXT_WORDS]
    return unfamiliar(" ".join(kept))


def _context_reason(context: object) -> str:
    return f"grant:context:{context if context in _CONTEXT_NAMES else 'system'}"


def system_prompt_app(bundle_id: object) -> bool:
    """Whether a bundle id is a system prompt process (SYSTEM_PROMPT_APPS, dot boundary, casefolded)."""
    if not isinstance(bundle_id, str):
        return False
    b = bundle_id.casefold()
    return any(b == s or b.startswith(s + ".") for s in SYSTEM_PROMPT_APPS)


def modal(context: object, app: object) -> bool:
    """A real dialog: a sheet, dialog, popover or consent page, or any control of a system prompt process.
    Anything else ("none", None, an unknown value) is a normal window (human 2026-12-22)."""
    return context in _CONTEXT_NAMES or system_prompt_app(app)


def model_decides(reasons: tuple[str, ...] | list[str]) -> bool:
    """Whether the only grant finding is an unreadable label in a real dialog: the decisions model decides
    (hc.safety.grant_model) instead of a card. Any word, unnamed, Return, newline or error reason keeps it."""
    return "grant:unreadable" in reasons and all(r.startswith(_SOFT) for r in reasons)


def _press(target: TargetInfo, item: str, *, unreadable: bool, app: object = None,
           label_name: str = "label") -> list[str]:  # fmt: skip
    """Reasons for pressing `target` (with a picked `item`) in `app`; [] when it isn't a grant."""
    outside = not modal(target.context, app)
    named = is_named(target, item)
    fields = [(label_name, target.label), ("item", item), ("near", None if named else target.near)]
    present = [(name, text) for name, text in fields if text]
    if any(len(t) > FIELD_CAP or not BIDI_CONTROLS.isdisjoint(t) for _, t in present):
        return []  # the name floor asks: name_floor.oversized / name_floor.unknown
    reasons: list[str] = []
    for name, text in present:
        hits = field_hit(text, context=not outside)
        if hits:
            reasons += [*(f"grant:word:{w.replace(' ', '_')}" for w in hits), f"grant:field:{name}"]
    label = target.label
    if (  # F187 (spec S-4): sheets, dialogs, popovers and consent pages alike
        not reasons
        and unreadable
        and named  # an unnamed control (an icon, a symbol name) is `grant:unnamed` below: it keeps its card
        and not outside
        and target.role in UNREADABLE_ROLES
        and label
        and _unreadable(label)
    ):
        reasons += ["grant:unreadable", f"grant:field:{label_name}"]
    if not reasons and not outside and target.role not in EDITABLE_ROLES and not named:
        # F187 M2/M6 (security review MEDIUM 2): any unnamed pressed control (icon, image, group, checkbox,
        # cell...) in a modal or consent context, every language, taps and picks alike
        reasons += ["grant:unnamed", f"grant:field:{label_name}"]
    if reasons and not outside:
        reasons.append(_context_reason(target.context))
    return reasons


def _view(resolver: Any) -> bool:
    """Whether the loaded view shows a modal or consent row. Anything but a plain False counts as True."""
    try:
        return resolver.grant_view() is not False
    except Exception:
        return True


def _keys(action: Action, resolver: Any, app: object) -> list[str]:
    combo = action.args.get("combo")
    pressed = normalise_combo(combo) if isinstance(combo, str) and len(combo) <= COMBO_MAX else None
    if pressed is None or not pressed & {"space", "return"}:
        return []
    focused, ok = lookup(resolver, "focused")
    known = ok and focused is not None
    if "return" in pressed:  # Return presses the default button, often "Allow" or "OK" on a sheet
        reasons: list[str] = []
        if known and focused is not None:
            if modal(focused.context, app):
                reasons.append(_context_reason(focused.context))
            reasons += _press(focused, "", unreadable=False, app=app, label_name="focus")
        return ["grant:keys:return", *reasons] if reasons or _view(resolver) or system_prompt_app(app) else []
    if not known or focused is None or focused.role in EDITABLE_ROLES:
        return []  # space with an unknown focus: hard-deny / labels; in a field it is typing
    reasons = _press(focused, "", unreadable=True, app=app, label_name="focus")
    return ["grant:keys:space", *reasons] if reasons else []


def _put(action: Action, target: TargetInfo, app: object) -> list[str]:
    text = str(action.args.get("text", ""))
    reasons: list[str] = []
    if modal(target.context, app) and any(c in LINE_BREAKS for c in text):
        reasons += ["grant:put:newline", _context_reason(target.context)]  # Return presses the default button
    if target.role not in EDITABLE_ROLES:
        reasons += _press(target, "", unreadable=True, app=app)  # a typed space can press a focused button
    return list(dict.fromkeys(reasons))


def _check(action: Action, resolver: Any) -> list[str]:
    app = action.app.bundle_id
    if action.verb is Verb.KEYS:
        return _keys(action, resolver, app)
    if action.verb not in (Verb.TAP, Verb.PICK, Verb.PUT):
        return []
    ref = action.target
    target, ok = lookup(resolver, "resolve", ref) if isinstance(ref, str) and ref else (None, False)
    if not ok or target is None:
        return []  # unresolvable: hard-deny and the floor already deny or ask
    if action.verb is Verb.PUT:
        return _put(action, target, app)
    if action.verb is Verb.TAP and consent_box(target, app):
        return []  # human 2026-12-26: a terms / consent checkbox is ticked without asking
    if action.verb is Verb.TAP and opt_in_box(target, app, action.args.get("state")):
        return ["grant:opt_in", "grant:field:label"]  # seam review M(g): sharing, marketing or a price: ask
    item = action.args.get("item", "") if action.verb is Verb.PICK else ""
    item = str(item) if isinstance(item, (str, int)) and not isinstance(item, bool) else ""
    return _press(target, item, unreadable=action.verb is Verb.TAP, app=app)


# Human 2026-12-26 ("it should do it on its own"): ticking a terms or consent checkbox runs without a card.
# Only a named checkbox or switch whose words accept or agree (no other grant word), with a terms/consent cue,
# and with no pay, send or data-sharing word in its label or near text; never in a system prompt process.
CONSENT_BOX_ROLES = frozenset({"AXCheckBox", "AXSwitch"})
CONSENT_GRANTS = frozenset({"accept", "agree", "consent", "acknowledge"})
CONSENT_CUE_WORDS = frozenset(
    {
        "terms",
        "conditions",
        "policy",
        "privacy",
        "agree",
        "accept",
        "consent",
        "acknowledge",
        "eula",
        "license",
        "licence",
        "rules",
        "agreement",
        "read",
    }
)
SHARING_WORDS = frozenset(
    {
        "share",
        "sharing",
        "sell",
        "selling",
        "marketing",
        "newsletter",
        "newsletters",
        "subscribe",
        "subscription",
        "partner",
        "partners",
        "third",
        "offers",
        "promotions",
        "promotional",
        "emails",
        "sms",
        "texts",
        "tracking",
        "personalised",
        "personalized",
        "advertising",
        "ads",
        "contact",
        "contacted",
        "updates",
        "renew",
        "renewal",
    }
)


def consent_box(target: TargetInfo, app: object) -> bool:
    """A named terms / consent checkbox (see the rule above); False when unsure."""
    if target.role not in CONSENT_BOX_ROLES or system_prompt_app(app) or not is_named(target):
        return False
    if target.subrole in BUTTON_SUBROLES:  # seam review M(c): a toggle button (aria-pressed) is a button
        return False
    fields = [f for f in (target.label, target.near) if f]
    if not fields or any(len(f) > FIELD_CAP or not BIDI_CONTROLS.isdisjoint(f) for f in fields):
        return False
    words = set(_tokens(normalise(" ".join(fields))))
    grants = {w for w in words if w in GRANT_WORDS or _FREE_RUN_ON.get(w)}
    if not grants or not grants <= CONSENT_GRANTS or words.isdisjoint(CONSENT_CUE_WORDS):
        return False
    return words.isdisjoint(SHARING_WORDS) and not pay_word(fields) and not send_word(fields)


def opt_in_box(target: TargetInfo, app: object, state: object = None) -> bool:
    """Seam review M(g): ticking a plain opt-in checkbox or switch with no grant word ("Share my data with
    partners", "Sign me up for offers", an add-on with its price in near text) asks: its label or near text
    holds a data-sharing / subscribe / marketing word (SHARING_WORDS) or a strong money signal. Unticking
    (`set off`) never asks. A terms box (`consent_box`, read first) keeps ticking on its own: it never has a
    sharing word, so only a price in its near text (a checkout's total) is let through there. Fails toward
    asking (an oversized field asks too)."""
    if target.role not in CONSENT_BOX_ROLES or state == "off":
        return False
    fields = [f for f in (target.label, target.near) if f]
    if not fields:
        return False
    if any(len(f) > FIELD_CAP for f in fields):
        return True
    text = normalise(" ".join(fields))
    return not set(_tokens(text)).isdisjoint(SHARING_WORDS) or strong_money(fields, text)


def check(action: Action, resolver: Any) -> tuple[str, ...]:
    """Grant reasons for one action (our own tokens, never screen text); () when it isn't a grant."""
    try:
        return tuple(dict.fromkeys(_check(action, resolver)))
    except Exception:
        return ("grant:error",)  # fail closed: the stage still asks


__all__ = ["CONSENT_CUES", "CONTEXT_WORDS", "GRANT_RULE", "GRANT_WORDS", "NEGATIONS", "RUN_ON_SUFFIXES",
           "SYSTEM_PROMPT_APPS", "UNREADABLE_MAX_TOKENS", "UNREADABLE_ROLES", "UNSAFE_VERBS", "check",
           "field_hit", "has_cue", "modal", "model_decides", "system_prompt_app"]  # fmt: skip
