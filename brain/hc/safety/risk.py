"""Risk stage v1 (spec S-2, F045): offline heuristics, no model call. Runs after always-confirm and right
before the name floor.

Outcomes (rule ids pinned in `safety/rules/risk.toml`, which holds the keyword lists and app table):
- `risk.reversible_change` (note only since F187, ADR 0055): a tap or pick on an easy-to-undo control
  (archive, move, mark, flag, snooze; or a toggle) in a mail or productivity app just runs: allow with the
  reason `note:risk.reversible_change`, never a card.
- `risk.select_all_erase` (must): a selection earlier in the agent's turn, then a `put`, an erasing key
  or an erasing menu item. Selections: `keys cmd+a` in any spelling, shift with a navigation key (arrows,
  home, end, pageup, pagedown, any other modifiers: shift+left, cmd+shift+up), or a tap or pick on a
  "Select All" item. Found by keys and names, not by the classifier's intent (which calls backspace in a
  text area typing). Erasing keys: delete/forwarddelete with any modifiers, cmd+x, cmd+v, and keys that
  type over a selection (printable, space, return, with no cmd/ctrl/alt); an unparseable combo counts
  too. Erasing menu items: a tap or pick named by `erase_menu_words` (cut, paste, clear, ...).
- `risk.high_risk_app` (must): terminals, code editors and IDEs too since F187 (L30); any app-touching
  verb (hard_deny.APP_TOUCHING, so look/find/scroll too) in
  a high-risk app, or launching one (by `launch_target()`'s bundle). Bundle ids casefolded, dot boundary.
- `risk.unsure` (note only since F187): an unknown verb, an unresolved or missing target for tap/put/pick, or
  a classification that couldn't read the resolver: `note:risk.unsure`. Those unreadable facts are one tap
  through the name floor and always-confirm (security review H1), not here. Exempt verbs allow.
- `risk.error` (must): anything inside the stage raised. Soft-fails here instead of the gate's deny
  fallback; CancelledError, KeyboardInterrupt and SystemExit propagate.

Ids and reasons are this module's own constants (REASONS), never label text, keywords or classifier
reasons, and none contains a name-floor word (F039: the floor's words are never re-emitted here).

Sequence memory (risk_memory.py) lives on the stage instance, so one Gate must be reused for a session
(F030 builds `Gate(default_stages())` once). Every action is recorded, as flags only, before any heuristic
that can raise. An unresolved tap or pick, or a failure while reading the flags, counts as both a
selection and an erase (over-confirming is the safe direction). A control's name is its label, or its
label plus `near` when the label doesn't name it (intent.is_named: blank, "Button", an SF Symbol name).

Model decisions (F046, ADR 0007; F092, ADR 0018): this stage stays sync and reads the F046 seam
`GateContext.decision` (a Verdict, None in production). The live model call is awaited by the next stage,
`risk_model` (risk_model.py, through `GateContext.checks`), which maps its Verdict with `verdict_result`.
Either way the verdict is combined most-restrictive, so it can only raise: `ask` adds `risk.model_ask` (must),
`deny` adds `risk.model_deny` (deny), `no_risk` adds nothing. `None` means heuristics only. A verdict for
another action (stale), or anything that isn't exactly a Verdict holding an ActionId and a DecisionAnswer, is
`risk.error`. The verdict is validated first, so a matching `deny` stays `deny` on every error return.
The older `check` hook (a RiskCheck, F045) is combined the same way; its ids must be RISK_RULES and
its reasons REASONS.
"""

import contextlib
import functools
import importlib.resources
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from hc.core.action import Action, Verb
from hc.core.ids import ActionId
from hc.core.match import FIELD_CAP, has_phrase, normalise
from hc.decide.verdict import DecisionAnswer, Verdict
from hc.safety.gate import NOTE, REASON, RULE_ID, STRICTNESS, GateContext, Outcome, StageResult
from hc.safety.hard_deny import APP_TOUCHING, EXEMPT, RulesError, launch_target
from hc.safety.intent import TargetInfo, classify, is_named, lookup, normalise_combo
from hc.safety.name_floor import FLOOR_WORDS
from hc.safety.risk_memory import MEMORY_ACTIONS, MEMORY_AGENTS, RiskMemory, Seen
from hc.safety.risk_memory import erases as combo_erases
from hc.safety.risk_memory import selects as combo_selects

REVERSIBLE, SELECT_ALL_ERASE, HIGH_RISK_APP, UNSURE, ERROR, MODEL_ASK, MODEL_DENY = (
    "risk.reversible_change",
    "risk.select_all_erase",
    "risk.high_risk_app",
    "risk.unsure",
    "risk.error",
    "risk.model_ask",
    "risk.model_deny",
)
RISK_RULES = frozenset({REVERSIBLE, SELECT_ALL_ERASE, HIGH_RISK_APP, UNSURE, ERROR, MODEL_ASK, MODEL_DENY})
REASONS = ("risk:keyword", "risk:toggle", "risk:select_all_erase", "risk:high_risk_app",
           "risk:launch_high_risk", "risk:unresolved", "risk:unknown_verb", "risk:unclassified",
           "risk:error", "risk:model_ask", "risk:model_deny")  # fmt: skip
# The code-side floor: a rules file that drops any of these is refused (read from this Mac's Info.plists).
MIN_SELECT_WORDS = frozenset({"select all"})
MIN_ERASE_MENU_WORDS = frozenset({"cut", "paste"})
MIN_HIGH_RISK = frozenset(
    b.casefold()
    for b in ("com.apple.installer", "com.apple.ScriptEditor2", "com.apple.Automator", "com.apple.shortcuts",
              "com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable", "com.mitchellh.ghostty",
              "net.kovidgoyal.kitty", "com.github.wez.wezterm", "org.alacritty", "com.microsoft.VSCode",
              "com.todesktop.230313mzl4w4u92", "dev.zed.Zed", "com.apple.dt.Xcode",
              "com.microsoft.VSCodeInsiders", "com.vscodium", "com.jetbrains", "com.sublimetext",
              "com.exafunction.windsurf", "co.zeit.hyper", "org.tabby", "com.1password", "com.agilebits",
              "com.bitwarden", "com.dashlane", "org.keepassxc", "com.lastpass", "me.proton.pass",
              "in.sinew.Enpass-Desktop")
)  # fmt: skip  # F187 (L30, H4), F192 (LOW), 2026-12-22 HIGH: terminals, editors, IDEs, password managers
NOTE_ONLY = frozenset({"reversible_change", "unsure"})  # F187: tables the loader may go without
MODEL_TIMEOUT_S = 0.4  # F046's decision call (decide.check_decision's default), awaited before the gate
_TABLES = {
    "reversible_change": (REVERSIBLE, {"id", "words", "toggle_roles", "mail_apps", "productivity_apps"}),
    "select_all_erase": (SELECT_ALL_ERASE, {"id", "select_words", "erase_menu_words"}),
    "high_risk_app": (HIGH_RISK_APP, {"id", "bundles"}),
    "unsure": (UNSURE, {"id"}),
    "error": (ERROR, {"id"}),
    "model_ask": (MODEL_ASK, {"id"}),
    "model_deny": (MODEL_DENY, {"id"}),
}
_BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")
_KEYWORD = re.compile(r"[a-z]{2,32}(?: [a-z]{2,32}){0,3}")
_ROLE = re.compile(r"AX[A-Za-z]{1,64}")
_TARGETED = frozenset({Verb.TAP, Verb.PUT, Verb.PICK})
_PRESSED = frozenset({Verb.TAP, Verb.PICK})
_ERROR = StageResult(Outcome.CONFIRM_MUST, (ERROR,), ("risk:error",))
_UNKNOWN_SEEN = Seen(select_all=True, erase=True)


@dataclass(frozen=True, slots=True)
class RiskRules:
    heads_up_words: tuple[str, ...]
    toggle_roles: frozenset[str]
    mail_apps: frozenset[str]
    productivity_apps: frozenset[str]
    select_words: tuple[str, ...]
    erase_menu_words: tuple[str, ...]
    high_risk: frozenset[str]


def _strings(table: dict[str, Any], key: str) -> list[str]:
    values = table[key]
    if not isinstance(values, list) or not values or not all(isinstance(v, str) and v for v in values):
        raise RulesError(f"{key} must be a non-empty list of strings")
    return values


def _keywords(table: dict[str, Any], key: str) -> tuple[str, ...]:
    words = _strings(table, key)
    if not all(_KEYWORD.fullmatch(w) for w in words):
        raise RulesError(f"{key} must be lowercase words")
    if any(f in w for w in words for f in FLOOR_WORDS):
        raise RulesError(f"{key} may not hold a name-floor word (the floor's words are its own)")
    return tuple(words)


def _bundles(table: dict[str, Any], key: str) -> frozenset[str]:
    values = _strings(table, key)
    if not all(_BUNDLE.fullmatch(v) for v in values):
        raise RulesError(f"{key} holds something that is not a bundle id")
    return frozenset(v.casefold() for v in values)


def parse_rules(text: str) -> RiskRules:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise RulesError("risk rules file is not valid TOML") from None
    required = {"version", *_TABLES} - NOTE_ONLY
    if not required <= set(data) <= {"version", *_TABLES}:
        raise RulesError("risk rules file must have version = 1 and the v1 rule tables")
    if type(data["version"]) is not int or data["version"] != 1:
        raise RulesError("risk rules file must have version = 1 and the v1 rule tables")
    for name, (rule_id, keys) in _TABLES.items():
        if name in NOTE_ONLY and name not in data:
            continue  # F187: a note-only table may be dropped; it can't add a card either way
        table = data[name]
        if not isinstance(table, dict) or set(table) != keys or table["id"] != rule_id:
            raise RulesError(f"[{name}] must have exactly {sorted(keys)} and id = {rule_id!r}")
    rev, sel = data.get("reversible_change"), data["select_all_erase"]
    roles = _strings(rev, "toggle_roles") if rev is not None else []
    if not all(_ROLE.fullmatch(r) for r in roles):
        raise RulesError("toggle_roles must be AX role names")
    high = _bundles(data["high_risk_app"], "bundles")
    if not high >= MIN_HIGH_RISK:
        raise RulesError("high_risk_app.bundles must keep every built-in high-risk app")
    select, erase = _keywords(sel, "select_words"), _keywords(sel, "erase_menu_words")
    if not set(select) >= MIN_SELECT_WORDS or not set(erase) >= MIN_ERASE_MENU_WORDS:
        raise RulesError("select_all_erase must keep its built-in select and erase words")
    return RiskRules(
        heads_up_words=_keywords(rev, "words") if rev is not None else (),
        toggle_roles=frozenset(roles),
        mail_apps=_bundles(rev, "mail_apps") if rev is not None else frozenset(),
        productivity_apps=_bundles(rev, "productivity_apps") if rev is not None else frozenset(),
        select_words=select,
        erase_menu_words=erase,
        high_risk=high,
    )


def load_rules(path: Path) -> RiskRules:
    """Test hook: parse a rules file at an explicit path."""
    return parse_rules(Path(path).read_text(encoding="utf-8"))


def _read_default() -> str:
    return importlib.resources.files("hc.safety.rules").joinpath("risk.toml").read_text(encoding="utf-8")


@functools.cache
def default_rules() -> RiskRules:
    """The shipped rules, read once per process."""
    return parse_rules(_read_default())


class RiskCheck(Protocol):
    """F046's hook: sees the action and the heuristic result; its answer can only raise the outcome."""

    def __call__(self, action: Action, ctx: GateContext, heuristic: StageResult) -> StageResult: ...


def _under(bundle: str, ids: frozenset[str]) -> bool:
    return any(bundle == i or bundle.startswith(i + ".") for i in ids)


def _name(target: TargetInfo | None, item: str) -> str:
    """The control's name and the picked item, normalised: the label, plus `near` when the label doesn't
    name the control (blank, a placeholder like "Button", an SF Symbol name)."""
    if target is None:
        return normalise(item[:FIELD_CAP])
    parts = (target.label, item) if is_named(target) else (target.label, target.near, item)
    return normalise(" ".join(p[:FIELD_CAP] for p in parts if p))


def _item(action: Action) -> str:
    item = action.args.get("item", "")
    return str(item) if isinstance(item, (str, int)) and not isinstance(item, bool) else ""


class RiskStage:
    name = "risk"

    def __init__(self, rules: RiskRules, check: RiskCheck | None = None) -> None:
        if type(rules) is not RiskRules:
            raise TypeError("RiskStage needs RiskRules")
        if check is not None and not callable(check):
            raise TypeError("RiskStage.check must be callable")
        self.rules, self.check, self.memory = rules, check, RiskMemory()

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        model = _model_result(action, ctx)  # validated first: a matching deny survives every error return
        error = _ERROR_DENY if model is _MODEL_DENY else _ERROR
        try:
            agent, turn = action.agent.id, action.turn
        except Exception:
            return error
        try:
            seen, target, ok = self._seen(action, ctx)
        except Exception:
            with contextlib.suppress(Exception):
                self.memory.record(agent, turn, _UNKNOWN_SEEN)
            return error
        try:
            prior = self.memory.record(agent, turn, seen)
            result = self._heuristics(action, ctx, target, ok, prior and seen.erase)
            if self.check is not None and result is not _ALLOW_EXEMPT:
                result = _combine(result, self.check(action, ctx, result))
            return result if model is None else _combine(result, model)
        except Exception:
            return error

    def _seen(self, action: Action, ctx: GateContext) -> tuple[Seen, TargetInfo | None, bool]:
        """Flags for the memory, plus the resolved target (read once, shared with the heuristics)."""
        verb, target, ok = action.verb, None, True
        if type(verb) is Verb and verb in _TARGETED:
            ref = action.target
            target, ok = (
                lookup(ctx.resolver, "resolve", ref) if isinstance(ref, str) and ref else (None, False)
            )
        if verb is Verb.KEYS:
            combo = action.args.get("combo")
            pressed = normalise_combo(combo) if isinstance(combo, str) and len(combo) <= 200 else None
            return Seen(select_all=combo_selects(pressed), erase=combo_erases(combo)), target, ok
        if verb is Verb.PUT:
            return Seen(select_all=False, erase=True), target, ok
        if verb in _PRESSED:
            if not ok or target is None:
                return _UNKNOWN_SEEN, target, ok  # can't tell what was pressed: assume the worst
            words = _name(target, _item(action))
            selects = any(has_phrase(words, w) for w in self.rules.select_words)
            erases = any(has_phrase(words, w) for w in self.rules.erase_menu_words)
            return Seen(select_all=selects, erase=erases), target, ok
        return Seen(select_all=False, erase=False), target, ok

    def _heuristics(
        self, action: Action, ctx: GateContext, target: TargetInfo | None, ok: bool, erase_after_select: bool
    ) -> StageResult:
        verb = action.verb
        known = type(verb) is Verb
        if known and verb in EXEMPT:
            return _ALLOW_EXEMPT
        hits: list[tuple[Outcome, str, str]] = []
        note = Outcome.ALLOW  # F187: just runs, with a note
        if not known:
            hits.append((note, UNSURE, "risk:unknown_verb"))
        must = Outcome.CONFIRM_MUST
        if erase_after_select:
            hits.append((must, SELECT_ALL_ERASE, "risk:select_all_erase"))
        bundle = action.app.bundle_id.casefold()
        # A launch leaves the task's app untouched: only the launched app's risk counts (human 2026-12-22)
        touches_source = not known or (verb in APP_TOUCHING and verb is not Verb.LAUNCH)
        if touches_source and _under(bundle, self.rules.high_risk):
            hits.append((must, HIGH_RISK_APP, "risk:high_risk_app"))
        if verb is Verb.LAUNCH:
            launched, _ = launch_target(action, ctx)
            if launched is not None and _under(launched.casefold(), self.rules.high_risk):  # F192 R1
                hits.append((must, HIGH_RISK_APP, "risk:launch_high_risk"))
        if known and verb in _TARGETED and (not ok or target is None):
            hits.append((note, UNSURE, "risk:unresolved"))
        reasons = classify(action, ctx.resolver).reasons
        if "unknown-verb" in reasons or "resolver-error" in reasons:
            hits.append((note, UNSURE, "risk:unclassified"))
        if verb in _PRESSED and target is not None:
            hits += self._heads_up(action, bundle, target)
        return _result(hits)

    def _heads_up(self, action: Action, bundle: str, target: TargetInfo) -> list[tuple[Outcome, str, str]]:
        rules = self.rules
        if not _under(bundle, rules.mail_apps | rules.productivity_apps):
            return []
        if target.role in rules.toggle_roles:
            return [(Outcome.ALLOW, REVERSIBLE, "risk:toggle")]
        words = _name(target, _item(action) if action.verb is Verb.PICK else "")
        if any(has_phrase(words, w) for w in rules.heads_up_words):
            return [(Outcome.ALLOW, REVERSIBLE, "risk:keyword")]
        return []


_ALLOW_EXEMPT = StageResult(Outcome.ALLOW)
_MODEL_DENY = StageResult(Outcome.DENY, (MODEL_DENY,), ("risk:model_deny",))
_ERROR_DENY = StageResult(Outcome.DENY, (ERROR, MODEL_DENY), ("risk:error", "risk:model_deny"))
_FROM_ANSWER = {
    DecisionAnswer.NO_RISK: StageResult(Outcome.ALLOW),
    DecisionAnswer.ASK: StageResult(Outcome.CONFIRM_MUST, (MODEL_ASK,), ("risk:model_ask",)),
    DecisionAnswer.DENY: _MODEL_DENY,
}


def _model_result(action: Action, ctx: GateContext) -> StageResult | None:
    """ctx.decision as a stage result: None if absent, _ERROR unless it is exactly this action's Verdict."""
    try:
        decision = ctx.decision
        return None if decision is None else verdict_result(decision, action.id)
    except Exception:
        return _ERROR


def verdict_result(verdict: object, action_id: object) -> StageResult:
    """The verdict as a stage result. Raises (caught: risk.error) unless it is this action's exact Verdict."""
    if type(verdict) is not Verdict:
        raise TypeError("GateContext.decision is not a Verdict")
    bound, answer = verdict.action_id, verdict.answer
    if type(bound) is not ActionId or type(answer) is not DecisionAnswer or bound != action_id:
        raise ValueError("the verdict is for another action or is malformed")
    return _FROM_ANSWER[answer]


def _result(hits: list[tuple[Outcome, str, str]]) -> StageResult:
    """The strictest hit decides. Allow hits are notes (F187): no rule id, the reason `note:<rule id>`."""
    if not hits:
        return StageResult(Outcome.ALLOW)
    if all(h[0] is Outcome.ALLOW for h in hits):
        return StageResult(Outcome.ALLOW, (), tuple(dict.fromkeys(f"{NOTE}{h[1]}" for h in hits)))
    hits = [h for h in hits if h[0] is not Outcome.ALLOW]
    hits.sort(key=lambda h: -STRICTNESS[h[0]])  # stable: strictest first, then in the order found
    outcome = hits[0][0]
    rule_ids = tuple(dict.fromkeys(h[1] for h in hits))
    return StageResult(outcome, rule_ids, tuple(dict.fromkeys(h[2] for h in hits)))


def _ours(text: object, pattern: re.Pattern[str]) -> bool:
    return (
        type(text) is str and pattern.fullmatch(text) is not None and not any(w in text for w in FLOOR_WORDS)
    )


def _combine(heuristic: StageResult, other: object) -> StageResult:
    """The most restrictive of the two. Anything malformed from the check raises (caught: risk.error)."""
    if (
        type(other) is not StageResult
        or type(other.outcome) is not Outcome
        or other.outcome not in STRICTNESS
    ):
        raise TypeError("risk check returned something that isn't a StageResult")
    if type(other.rule_ids) is not tuple or type(other.reasons) is not tuple:
        raise TypeError("risk check returned malformed ids")
    if not all(_ours(r, RULE_ID) and r in RISK_RULES for r in other.rule_ids):
        raise ValueError("risk check returned a rule id that isn't the risk stage's")
    if not all(_ours(r, REASON) and r in REASONS for r in other.reasons):
        raise ValueError("risk check returned a reason that isn't the risk stage's")
    if other.outcome is not Outcome.ALLOW and not other.rule_ids:
        raise ValueError("risk check raised the outcome without a rule id")
    outcome = max(heuristic.outcome, other.outcome, key=STRICTNESS.__getitem__)
    rule_ids = tuple(dict.fromkeys((*heuristic.rule_ids, *other.rule_ids)))
    return StageResult(outcome, rule_ids, tuple(dict.fromkeys((*heuristic.reasons, *other.reasons))))


__all__ = ["ERROR", "EXEMPT", "HIGH_RISK_APP", "MEMORY_ACTIONS", "MEMORY_AGENTS", "MIN_ERASE_MENU_WORDS",
           "MIN_HIGH_RISK", "MIN_SELECT_WORDS", "MODEL_ASK", "MODEL_DENY",
           "MODEL_TIMEOUT_S", "REASONS", "REVERSIBLE", "RISK_RULES", "SELECT_ALL_ERASE", "UNSURE",
           "RiskCheck", "RiskRules", "RiskStage", "default_rules", "load_rules", "parse_rules",
           "verdict_result"]  # fmt: skip
