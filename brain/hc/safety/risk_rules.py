"""Risk rules file (spec S-2, F045; ADR 0066): the risk stage's rule ids, reasons and code-side floors, and
the strict loader for `rules/risk.toml`. Split out of hc.safety.risk for size; hc.safety.risk re-exports
all of it and owns reading the shipped file (`default_rules`).

Weakening edits are refused at load: an empty list, a dropped built-in high-risk app or password manager, a
missing select or erase word, a keyword holding a name-floor word. Never raises anything but RulesError on a
bad file.
"""

import re
import tomllib
from dataclasses import dataclass
from typing import Any

from hc.safety.hard_deny import RulesError
from hc.safety.name_floor import FLOOR_WORDS

REVERSIBLE, SELECT_ALL_ERASE, HIGH_RISK_APP, PASSWORD_MANAGER, UNSURE, ERROR, MODEL_ASK, MODEL_DENY = (
    "risk.reversible_change",
    "risk.select_all_erase",
    "risk.high_risk_app",
    "risk.password_manager",
    "risk.unsure",
    "risk.error",
    "risk.model_ask",
    "risk.model_deny",
)
RISK_RULES = frozenset({REVERSIBLE, SELECT_ALL_ERASE, HIGH_RISK_APP, PASSWORD_MANAGER, UNSURE, ERROR,
                        MODEL_ASK, MODEL_DENY})  # fmt: skip
REASONS = ("risk:keyword", "risk:toggle", "risk:select_all_erase", "risk:high_risk_app",
           "risk:launch_high_risk", "risk:password_manager", "risk:launch_password_manager",
           "risk:unresolved", "risk:unknown_verb", "risk:unclassified", "risk:error", "risk:model_ask",
           "risk:model_deny")  # fmt: skip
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
              "com.exafunction.windsurf", "co.zeit.hyper", "org.tabby")
)  # fmt: skip  # F187 (L30, H4), F192 (LOW): terminals, editors, IDEs (a note since ADR 0066)
MIN_PASSWORD_MANAGERS = frozenset(
    b.casefold()
    for b in ("com.1password", "com.agilebits", "com.bitwarden", "com.dashlane", "org.keepassxc",
              "com.lastpass", "me.proton.pass", "in.sinew.Enpass-Desktop")
)  # fmt: skip  # security pass 2026-12-22 HIGH; ADR 0066: always asks, no switch
NOTE_ONLY = frozenset({"reversible_change", "unsure"})  # F187: tables the loader may go without
_TABLES = {
    "reversible_change": (REVERSIBLE, {"id", "words", "toggle_roles", "mail_apps", "productivity_apps"}),
    "select_all_erase": (SELECT_ALL_ERASE, {"id", "select_words", "erase_menu_words"}),
    "high_risk_app": (HIGH_RISK_APP, {"id", "bundles"}),
    "password_manager": (PASSWORD_MANAGER, {"id", "bundles"}),
    "unsure": (UNSURE, {"id"}),
    "error": (ERROR, {"id"}),
    "model_ask": (MODEL_ASK, {"id"}),
    "model_deny": (MODEL_DENY, {"id"}),
}
_BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")
_KEYWORD = re.compile(r"[a-z]{2,32}(?: [a-z]{2,32}){0,3}")
_ROLE = re.compile(r"AX[A-Za-z]{1,64}")


@dataclass(frozen=True, slots=True)
class RiskRules:
    heads_up_words: tuple[str, ...]
    toggle_roles: frozenset[str]
    mail_apps: frozenset[str]
    productivity_apps: frozenset[str]
    select_words: tuple[str, ...]
    erase_menu_words: tuple[str, ...]
    high_risk: frozenset[str]
    password_managers: frozenset[str] = frozenset()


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
    vaults = _bundles(data["password_manager"], "bundles")
    if not vaults >= MIN_PASSWORD_MANAGERS:
        raise RulesError("password_manager.bundles must keep every built-in password manager")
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
        password_managers=vaults,
    )


__all__ = ["ERROR", "HIGH_RISK_APP", "MIN_ERASE_MENU_WORDS", "MIN_HIGH_RISK", "MIN_PASSWORD_MANAGERS",
           "MIN_SELECT_WORDS", "MODEL_ASK", "MODEL_DENY", "NOTE_ONLY", "PASSWORD_MANAGER", "REASONS",
           "REVERSIBLE", "RISK_RULES", "SELECT_ALL_ERASE", "UNSURE", "RiskRules", "RulesError",
           "parse_rules"]  # fmt: skip
