"""Pinned launch names (F192 D5, Rev 1 R4/R5; `safety/rules/launch.toml`), loaded strictly, once per process.

- `[never_names]`: `self` and `system_security` lists of app names that are never opened, whatever the
  catalog holds (a planner name folding to one is denied before any lookup). The file may not drop the
  required ones (REQUIRED_SELF, REQUIRED_SYSTEM), as risk.toml may not drop terminals.
- `[well_known]`: each well-known app name mapped to the bundle ids it may be (R4). A name-tier hit for a
  well-known name on any other bundle is a look-alike (hc.safety.launch_resolve step 6a), and a well-known
  name is never itself a look-alike (hc.safety.lookalike).
The loader refuses unknown keys, an empty list, a name `scrub_name` refuses, a bundle id of the wrong shape,
and two pinned names that fold alike. `default_launch_rules()` also loads the pinned confusables data
eagerly (R5), so a broken file is a RulesError when the session starts (exit 10), not at the first launch.
"""

import functools
import importlib.resources
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from hc.core.catalog import fold, scrub_name
from hc.safety import confusables
from hc.safety.rule_error import RulesError

REQUIRED_SELF = frozenset({"handcuffs"})
REQUIRED_SYSTEM = frozenset({"system settings", "passwords", "keychain access"})
_BUNDLE = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
_NAME_MAX = 255


@dataclass(frozen=True, slots=True)
class LaunchRules:
    never_self: frozenset[str]  # folded names
    never_system: frozenset[str]
    well_known: Mapping[str, frozenset[str]]  # folded name -> casefolded bundle ids
    reference_names: tuple[str, ...]  # every pinned name as written (look-alike references)

    @property
    def pinned(self) -> frozenset[str]:
        return self.never_self | self.never_system | frozenset(self.well_known)


def _names(table: dict[str, Any], key: str) -> list[str]:
    values = table.get(key)
    if not isinstance(values, list) or not values or not all(isinstance(v, str) for v in values):
        raise RulesError(f"never_names.{key} must be a non-empty list of names")
    return [_name(v) for v in values]


def _name(value: str) -> str:
    if not value or len(value) > _NAME_MAX or scrub_name(value) is None or value != value.strip():
        raise RulesError("launch rules hold a name with a hidden, control or extra blank character")
    return value


def _ids(name: str, values: object) -> frozenset[str]:
    if not isinstance(values, list) or not values:
        raise RulesError(f"well_known {name!r} must map to a non-empty list of bundle ids")
    if not all(isinstance(v, str) and len(v) <= _NAME_MAX and _BUNDLE.fullmatch(v) for v in values):
        raise RulesError(f"well_known {name!r} holds something that is not a bundle id")
    return frozenset(v.casefold() for v in values)


def parse_launch_rules(text: str) -> LaunchRules:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise RulesError("launch rules file is not valid TOML") from None
    if set(data) != {"version", "never_names", "well_known"} or type(data["version"]) is not int:
        raise RulesError("launch rules must have version = 1, [never_names] and [well_known] only")
    never, known = data["never_names"], data["well_known"]
    if data["version"] != 1 or not isinstance(never, dict) or set(never) != {"self", "system_security"}:
        raise RulesError("launch rules: [never_names] must have exactly self and system_security")
    if not isinstance(known, dict) or not known:
        raise RulesError("launch rules: [well_known] must map names to bundle ids")
    self_names, system_names = _names(never, "self"), _names(never, "system_security")
    well_known = {fold(_name(name)): _ids(name, ids) for name, ids in known.items()}
    written = [*self_names, *system_names, *known]
    if len({fold(n) for n in written}) != len(written):
        raise RulesError("launch rules list one name twice (after folding)")
    rules = LaunchRules(
        never_self=frozenset(fold(n) for n in self_names),
        never_system=frozenset(fold(n) for n in system_names),
        well_known=MappingProxyType(well_known),
        reference_names=tuple(written),
    )
    if not rules.never_self >= REQUIRED_SELF or not rules.never_system >= REQUIRED_SYSTEM:
        raise RulesError("launch rules may not drop a required never-name (handcuffs, System Settings, "
                         "Passwords, Keychain Access)")  # fmt: skip
    return rules


def _read_default() -> str:
    return importlib.resources.files("hc.safety.rules").joinpath("launch.toml").read_text(encoding="utf-8")


@functools.cache
def default_launch_rules() -> LaunchRules:
    """The shipped launch rules, with the pinned confusables data checked first (R5: eager, at start)."""
    confusables.load()
    return parse_launch_rules(_read_default())
