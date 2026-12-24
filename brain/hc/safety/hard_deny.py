"""Hard-deny stage (spec S-3, F018): never allowed, not even with the user's confirmation.

Rules are data (`safety/rules/hard_deny.toml`), validated strictly and loaded once into frozen objects;
nothing writes them. First match wins, in this order: secure field, credential entry and unparseable keys
(F187, code rules: `deny.credential`, `deny.unparseable_keys`), our own app (bundle id or any handcuffs pid,
`GateContext.self_pids`), system security apps, apps outside the agent's allowed list. Bundle ids compare
casefolded. Anything that can't be told
(resolver errors, malformed data, unparseable keys, an ambiguous launch name) is denied.

`launch` (F192 D2/D3, ADR 0061): `launch_target` is the one entry point every caller uses (hard-deny, scope,
private mode, risk, the ticket body, the dispatcher, the card). It resolves the planner's name with
hc.safety.launch_resolve against `ctx.catalog` (None: the allowed apps; Private mode: only the private app)
and returns the exact bundle id of the one app, never casefolded. A name that resolves to nothing is denied
here with its own id: `launch.unknown`, `launch.ambiguous` (also a truncated catalog's name hit),
`launch.lookalike` (also a hidden character), `deny.self` / `deny.system_security` (never-names and never
candidates). The resolved id is checked again against the self and system lists, casefolded (Rev 1 R1).
"""

import functools
import importlib.resources
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hc.core.action import Action, IntentClass, Verb
from hc.core.catalog import AppCatalog, CatalogApp
from hc.safety.gate import GateContext, Outcome, StageResult
from hc.safety.intent import MODIFIERS, classify, is_secure, lookup, normalise_combo
from hc.safety.launch_resolve import REASONS, Kind, Never, Resolution, resolve
from hc.safety.launch_rules import LaunchRules, default_launch_rules
from hc.safety.rule_error import RulesError as RulesError  # re-exported: hc.safety.hard_deny.RulesError

SECURE, SELF, SYSTEM, NOT_ALLOWED = (
    "deny.secure_field",
    "deny.self",
    "deny.system_security",
    "deny.not_allowed",
)
CREDENTIAL, UNPARSEABLE_KEYS = "deny.credential", "deny.unparseable_keys"  # F187: code rules, no table
LOOKALIKE, AMBIGUOUS, UNKNOWN = "launch.lookalike", "launch.ambiguous", "launch.unknown"  # F192 D3
_LAUNCH_IDS = {
    Kind.HIDDEN: LOOKALIKE, Kind.LOOKALIKE: LOOKALIKE, Kind.AMBIGUOUS: AMBIGUOUS, Kind.TRUNCATED: AMBIGUOUS,
    Kind.UNKNOWN: UNKNOWN, Kind.NEVER_SELF: SELF, Kind.NEVER_SYSTEM: SYSTEM,
}  # fmt: skip
_NEVER_WHY = {SELF: "own-app", SYSTEM: "system-security-app"}
COMBO_MAX = 200
_TABLES = {"secure_field": SECURE, "self": SELF, "system_security": SYSTEM, "not_allowed": NOT_ALLOWED}
_KEYS = {
    "secure_field": {"id", "safe_keys"},
    "self": {"id", "prefixes"},
    "system_security": {"id", "bundles"},
    "not_allowed": {"id"},
}
_BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")
# Verbs that never touch an app. Everything else, including any verb added later, gets every rule.
EXEMPT = frozenset({Verb.SAY, Verb.ASK, Verb.DONE, Verb.FAIL, Verb.WAIT})
APP_TOUCHING = frozenset(Verb) - EXEMPT
# The only keys hard-deny may ever let through on a secure or unknown focus; the rules file may list fewer,
# never more (an edit adding a typing key is refused at load).
NON_EDITING = frozenset(
    k
    for k in (normalise_combo(c) for c in ("tab", "shift+tab", "escape", "up", "down", "left", "right"))
    if k
)
_TARGETED = frozenset({Verb.TAP, Verb.PUT, Verb.PICK})
# Vision-path pointer members (hc.cu.actions CLICKS, drag, scroll): human 2026-12-23 no-element decision.
VISION_POINTER_MEMBERS = frozenset({"left_click", "right_click", "middle_click", "double_click",
                                    "triple_click", "left_click_drag", "scroll"})  # fmt: skip
# chrome-focus (ADR 0066): window and browser shortcuts that insert no text, submit nothing and move no
# secret (no paste, cut, copy, select-all, undo, delete, Return or space). Allowed past the secure-field rule
# only when the resolver answered and reported no focus (a background browser reports none); a secure focus or
# a resolver error still denies them. Code, not rules data: the set may only shrink. Later stages still judge
# each one (cmd+w is a close, cmd+r an unlisted shortcut that asks, and so on).
_NO_TEXT_MAIN = (
    "l",
    "t",
    "n",
    "w",
    "r",
    "f",
    "g",
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "left",
    "right",
)
NO_TEXT_SHORTCUTS = frozenset(
    k
    for k in (
        *(normalise_combo(f"cmd+{m}") for m in _NO_TEXT_MAIN),
        *(normalise_combo(f"cmd+shift+{m}") for m in ("t", "n", "w", "r", "g")),
        normalise_combo("ctrl+tab"),
        normalise_combo("ctrl+shift+tab"),
    )
    if k
)


@dataclass(frozen=True, slots=True)
class HardDenyRules:
    safe_keys: frozenset[frozenset[str]]
    self_prefixes: tuple[str, ...]
    system_bundles: frozenset[str]


def _strings(table: dict[str, Any], key: str, where: str) -> list[str]:
    values = table[key]
    if not isinstance(values, list) or not values or not all(isinstance(v, str) and v for v in values):
        raise RulesError(f"{where}.{key} must be a non-empty list of strings")
    return values


def _bundles(values: list[str], where: str) -> list[str]:
    if not all(_BUNDLE.fullmatch(v) for v in values):
        raise RulesError(f"{where} holds something that is not a bundle id")
    return [v.casefold() for v in values]


def parse_rules(text: str) -> HardDenyRules:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise RulesError("rules file is not valid TOML") from None
    if set(data) != {"version", *_TABLES} or type(data["version"]) is not int or data["version"] != 1:
        raise RulesError("rules file must have version = 1 and exactly the v1 rule tables")
    for name, rule_id in _TABLES.items():
        table = data[name]
        if not isinstance(table, dict) or set(table) != _KEYS[name] or table["id"] != rule_id:
            raise RulesError(f"[{name}] must have exactly {sorted(_KEYS[name])} and id = {rule_id!r}")
    safe = [normalise_combo(k) for k in _strings(data["secure_field"], "safe_keys", "secure_field")]
    if any(k is None for k in safe):
        raise RulesError("secure_field.safe_keys holds a key combo that doesn't parse")
    if not set(k for k in safe if k is not None) <= NON_EDITING:
        raise RulesError("secure_field.safe_keys may only list non-editing keys (tab, escape, arrows)")
    return HardDenyRules(
        safe_keys=frozenset(k for k in safe if k is not None),
        self_prefixes=tuple(_bundles(_strings(data["self"], "prefixes", "self"), "self.prefixes")),
        system_bundles=frozenset(
            _bundles(_strings(data["system_security"], "bundles", "system_security"), "system_security")
        ),
    )


def load_rules(path: Path) -> HardDenyRules:
    """Test hook: parse a rules file at an explicit path."""
    return parse_rules(Path(path).read_text(encoding="utf-8"))


def _read_default() -> str:
    return importlib.resources.files("hc.safety.rules").joinpath("hard_deny.toml").read_text(encoding="utf-8")


@functools.cache
def default_rules() -> HardDenyRules:
    """The shipped rules, read once per process."""
    return parse_rules(_read_default())


class HardDenyStage:
    name = "hard_deny"

    def __init__(self, rules: HardDenyRules, launch: LaunchRules | None = None) -> None:
        if type(rules) is not HardDenyRules:
            raise TypeError("HardDenyStage needs HardDenyRules")
        self._rules = rules
        self._launch = launch if launch is not None else default_launch_rules()  # F192 R5: loads at start
        if type(self._launch) is not LaunchRules:
            raise TypeError("HardDenyStage needs LaunchRules")

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        if action.verb in EXEMPT:
            return StageResult(Outcome.ALLOW)
        why = self._secure(action, ctx)
        if why is not None:
            return StageResult(Outcome.DENY, (SECURE,), (why,))
        if action.verb is Verb.KEYS and not _parseable(action.args.get("combo")):
            return StageResult(Outcome.DENY, (UNPARSEABLE_KEYS,), ("keys-unparseable",))
        if _credential(action, ctx):
            return StageResult(Outcome.DENY, (CREDENTIAL,), ("credential-entry",))
        if action.app.pid is not None and action.app.pid in ctx.self_pids:
            return StageResult(Outcome.DENY, (SELF,), ("own-process",))
        apps = [action.app.bundle_id.casefold()]
        launched: str | None = None
        if action.verb is Verb.LAUNCH:
            launched, _ = launch_target(action, ctx, self._launch)
            if launched is not None:
                apps.append(launched.casefold())  # Rev 1 R1: the rule lists are casefolded
        if any(self._is_self(app, ctx) for app in apps):
            return StageResult(Outcome.DENY, (SELF,), ("own-app",))
        if any(_under(app, self._rules.system_bundles) for app in apps):
            return StageResult(Outcome.DENY, (SYSTEM,), ("system-security-app",))
        allowed = {a.bundle_id.casefold() for a in ctx.allowed_apps}
        if apps[0] not in allowed:
            return StageResult(Outcome.DENY, (NOT_ALLOWED,), ("app-not-allowed",))
        if action.verb is Verb.LAUNCH and launched is None:
            kind = launch_resolution(action, ctx, self._launch).kind
            rule = _LAUNCH_IDS.get(kind, UNKNOWN)
            return StageResult(Outcome.DENY, (rule,), (_NEVER_WHY.get(rule) or REASONS[kind],))
        return StageResult(Outcome.ALLOW)

    def _secure(self, action: Action, ctx: GateContext) -> str | None:
        if action.verb in _TARGETED:
            target, ok = lookup(ctx.resolver, "resolve", action.target) if action.target else (None, False)
            if not ok or target is None:
                if action.verb is Verb.TAP and vision_pointer(ctx.resolver, action):
                    return None  # human 2026-12-23: a vision click at a point with no element can't type
                if action.verb is Verb.PUT and vision_typing(ctx.resolver, action):
                    return None  # the client refuses at post time if a password field has the cursor
                return "secure-unknown"
            return "secure-target" if is_secure(target) else None
        if action.verb is Verb.KEYS and vision_media(ctx.resolver, action):
            return None  # v0.2: a system media/volume key goes to the system, never into the focus
        if action.verb is Verb.KEYS:
            focused, ok = lookup(ctx.resolver, "focused")
            if ok and focused is not None and not is_secure(focused):
                return None  # a focused element we know isn't secure; no reported focus counts as unknown
            combo = action.args.get("combo")
            keys = normalise_combo(combo) if isinstance(combo, str) else None
            if keys is not None and keys in self._rules.safe_keys:
                return None
            if ok and focused is None and keys in NO_TEXT_SHORTCUTS:
                return None  # no reported focus, and the chord can't type into or out of a field (ADR 0066)
            plain = keys is not None and not keys & _CHORD_MODS
            if focused is None and plain and vision_typing(ctx.resolver, action):
                return None  # vision, focus not reported: the client's Secure Event Input check guards it
            return "secure-target" if ok and focused is not None else "secure-unknown"
        return None

    def _is_self(self, bundle: str, ctx: GateContext) -> bool:
        if bundle in {b.casefold() for b in ctx.self_bundle_ids}:
            return True
        return _under(bundle, self._rules.self_prefixes)


def vision_pointer(resolver: object, action: Action) -> bool:
    """A vision-path pointer step (a click, drag or scroll at a point; hc.cu.view policy_facts).

    Human 2026-12-23: such a step where AX finds no element is allowed; a click at a pixel can't type into a
    secure field (typing and keys there stay denied: the focus check). The client's window-ownership,
    topmost-window and stale-click guards still run at the point."""
    facts = getattr(resolver, "policy_facts", None)
    if not callable(facts):
        return False
    try:
        member = facts().get("member")
    except Exception:
        return False
    # security pass MEDIUM: the step must be this computer-use step (a stale view never covers a line action)
    return member in VISION_POINTER_MEMBERS and action.args.get("cu") == member


# Typing members of the vision path (hc.safety.cu_body VERB_OF: type/paste -> put, key -> keys).
VISION_TYPING_MEMBERS = frozenset({"type", "paste", "key"})
_CHORD_MODS = MODIFIERS - {"shift"}  # a chord with these isn't plain typing


def vision_media(resolver: object, action: Action) -> bool:
    """A vision-path `media` step (ADR 0078): a system media or volume key posted at the HID tap. It never
    types into any element (the system handles it), so an unreadable or secure focus doesn't matter (human
    2026-12-21 voice direction: music by voice everywhere)."""
    facts = getattr(resolver, "policy_facts", None)
    if not callable(facts):
        return False
    try:
        member = facts().get("member")
    except Exception:
        return False
    return member == "media" and action.args.get("cu") == "media"


def vision_typing(resolver: object, action: Action) -> bool:
    """A vision-path typing step (type / paste / a plain key) whose app doesn't report the focused element.

    2026-12-23 (Granola, Electron and canvas apps hide their focus): macOS turns Secure Event Input on when
    a real password field has the cursor (native, Chromium and Electron password inputs), and the client
    refuses type / paste / key at post time while it's on (HCClient CuInput.guardTarget), with the front app
    unchanged. So the gate no longer refuses only because the focus is unknown. A focus the app reports as
    secure, card numbers in the text and the payment step still deny; Return keeps the send rule."""
    facts = getattr(resolver, "policy_facts", None)
    focus = getattr(resolver, "focus", "absent")
    if not callable(facts) or focus is not None:
        return False
    try:
        member = facts().get("member")
    except Exception:
        return False
    if member not in VISION_TYPING_MEMBERS or action.args.get("cu") != member:
        return False
    text = action.args.get("text")
    # security pass HIGH: whitespace-only text (a typed space presses a hidden focused button): no allowance
    return action.verb is not Verb.PUT or (isinstance(text, str) and bool(text.strip()))


def _parseable(combo: object) -> bool:
    """A key combo we can name: known key names, exactly one main key, at most COMBO_MAX characters."""
    if not isinstance(combo, str) or len(combo) > COMBO_MAX:
        return False
    pressed = normalise_combo(combo)
    return pressed is not None and len(pressed - MODIFIERS) == 1


def _credential(action: Action, ctx: GateContext) -> bool:
    """Typing a password, passcode, PIN or one-time code into any field (spec S-3, F187): the classifier's
    credential class. It never raises (classify is total)."""
    return classify(action, ctx.resolver).intent is IntentClass.CREDENTIAL


def _under(bundle: str, ids: tuple[str, ...] | frozenset[str]) -> bool:
    """bundle is one of ids, or nested under one on a dot boundary (com.apple.systempreferences.x)."""
    return any(bundle == i or bundle.startswith(i + ".") for i in ids)


def launch_catalog(ctx: GateContext) -> AppCatalog:
    """The catalog a launch resolves against: in Private mode only the private app (D7, never ctx.catalog),
    else the context's catalog snapshot, else its allowed apps (D1)."""
    if ctx.private_app is not None:
        return AppCatalog.of_refs(tuple(a for a in ctx.allowed_apps if a.bundle_id == ctx.private_app))
    return ctx.catalog if ctx.catalog is not None else AppCatalog.of_refs(ctx.allowed_apps)


def launch_resolution(action: Action, ctx: GateContext, rules: LaunchRules | None = None) -> Resolution:
    """The resolver's full answer for a `launch` action on this context (D2); never raises."""
    rules = rules if rules is not None else default_launch_rules()
    deny = default_rules()
    never = Never(self_prefixes=deny.self_prefixes, system_bundles=deny.system_bundles,
                  self_ids=frozenset(b.casefold() for b in ctx.self_bundle_ids),
                  self_pids=ctx.self_pids)  # fmt: skip
    return resolve(action.args.get("app"), launch_catalog(ctx), rules, never)


def launch_target(
    action: Action, ctx: GateContext, rules: LaunchRules | None = None
) -> tuple[str | None, str | None]:
    """(exact bundle id of the one app a `launch` name means, or None and why).

    The dispatcher must launch exactly this bundle id (and refuse if it differs), never re-resolve the name:
    the gate checked this id, and display names are untrusted. Callers fold it before any rule comparison.
    """
    got = launch_resolution(action, ctx, rules)
    if got.kind is Kind.ONE and got.app is not None:
        return got.app.bundle_id, None
    return None, REASONS.get(got.kind, "launch-unknown")


def launch_app(action: Action, ctx: GateContext) -> CatalogApp | None:
    """The one catalog entry a `launch` resolves to (its name for display lines), or None."""
    got = launch_resolution(action, ctx)
    return got.app if got.kind is Kind.ONE else None
