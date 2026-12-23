"""One-tap rules that are data (spec S-4, S-4a; ADR 0055 §§ 1, 2; F187; ADR 0067): the one send rule, where a
typed line break just runs, and the autonomy switches.

Autonomy (human 2026-12-22, ADR 0067): `[asks]` holds one bool per older one-tap class that the human
turned into "just runs" (delete incl. unplaced keys and the floor's delete word, quit, high-risk apps,
select-all-erase, and a tap into a long note in a normal window). false: the stage allows with
`note:<rule id>`; true: it asks as before. Only those five keys exist: send is `[send]`, and spend, grant,
password managers, secure fields and the never-rules have no switch. A file without `[asks]` asks for all
five (fail closed).

`rules/confirm.toml` is read once per process into a frozen ConfirmRules and never written. This is the only
module that names the send rule (`SEND_RULE`); every stage that asks for a send imports it, so turning sends
into "just runs" later is the one `tap` value plus its tests.

Line breaks (L24, security review H4): a put whose text holds a line break just runs only into an AXTextArea
with no modal (context exactly "none") that is either in an app on the editor list, or a web text area
(`in_web` True) in a browser with probe-pinned developer-tools facts that the field doesn't match. Any
missing,
unknown or malformed fact means it doesn't (judged like `keys return`). Pure; never raises.
"""

import functools
import importlib.resources
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hc.core.browsers import is_browser
from hc.safety.hard_deny import RulesError

SEND_RULE = "always_confirm.send"
_BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")
_ROLE = re.compile(r"AX[A-Za-z]{1,64}")
_PIN_KEYS = frozenset({"bundle_id", "role", "label", "subrole"})


@dataclass(frozen=True, slots=True)
class DevtoolsPin:
    """A browser's developer-tools text field, as a read-only AX probe recorded it (exact match)."""

    bundle_id: str  # casefolded
    role: str
    label: str
    subrole: str | None = None


@dataclass(frozen=True, slots=True)
class Asks:
    """ADR 0067: whether each relaxable class still asks (True, the safe default) or just runs (False)."""

    delete: bool = True
    quit: bool = True
    high_risk_app: bool = True
    select_all_erase: bool = True
    unreadable: bool = True

    def __post_init__(self) -> None:
        if not all(type(getattr(self, k)) is bool for k in ASK_KEYS):
            raise TypeError("Asks fields must be bools")


ASK_KEYS = ("delete", "quit", "high_risk_app", "select_all_erase", "unreadable")


@dataclass(frozen=True, slots=True)
class ConfirmRules:
    send_taps: bool
    editors: frozenset[str]  # casefolded bundle ids
    devtools: tuple[DevtoolsPin, ...] = ()
    asks: Asks = Asks()


def _bundle(value: object, where: str) -> str:
    if type(value) is not str or not _BUNDLE.fullmatch(value):
        raise RulesError(f"{where} holds something that is not a bundle id")
    return value.casefold()


def _pin(entry: object) -> DevtoolsPin:
    if not isinstance(entry, dict) or not {"bundle_id", "role", "label"} <= set(entry) <= _PIN_KEYS:
        raise RulesError("each line_breaks.devtools entry needs bundle_id, role, label (and maybe subrole)")
    role, label, subrole = entry["role"], entry["label"], entry.get("subrole")
    if type(role) is not str or not _ROLE.fullmatch(role):
        raise RulesError("line_breaks.devtools role must be an AX role")
    if subrole is not None and (type(subrole) is not str or not _ROLE.fullmatch(subrole)):
        raise RulesError("line_breaks.devtools subrole must be an AX role")
    if type(label) is not str or not label.strip():
        raise RulesError("line_breaks.devtools label must be a non-empty string")
    if not is_browser(entry["bundle_id"]):
        raise RulesError("line_breaks.devtools entries must name a known browser")
    return DevtoolsPin(_bundle(entry["bundle_id"], "devtools"), role, label, subrole)


def _asks(table: object) -> Asks:
    if not isinstance(table, dict) or set(table) != set(ASK_KEYS):
        raise RulesError(f"[asks] must have exactly {list(ASK_KEYS)}")
    if not all(type(v) is bool for v in table.values()):
        raise RulesError("[asks] values must be true or false")
    return Asks(**table)


def parse_rules(text: str) -> ConfirmRules:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise RulesError("confirm rules file is not valid TOML") from None
    if (
        not {"version", "send", "line_breaks"} <= set(data) <= {"version", "send", "line_breaks", "asks"}
        or type(data["version"]) is not int
        or data["version"] != 1
    ):
        raise RulesError("confirm rules file must have version = 1, [send] and [line_breaks]")
    send, breaks = data["send"], data["line_breaks"]
    if not isinstance(send, dict) or not {"id"} <= set(send) <= {"id", "tap"} or send["id"] != SEND_RULE:
        raise RulesError(f"[send] must have exactly id = {SEND_RULE!r} (and maybe tap)")
    if type(send.get("tap", True)) is not bool:
        raise RulesError("[send] tap must be true or false")
    if not isinstance(breaks, dict) or not {"editors"} <= set(breaks) <= {"editors", "devtools"}:
        raise RulesError("[line_breaks] must have editors (and maybe devtools)")
    editors = breaks["editors"]
    if not isinstance(editors, list) or not editors:
        raise RulesError("line_breaks.editors must be a non-empty list of bundle ids")
    pins = breaks.get("devtools", [])
    if not isinstance(pins, list):
        raise RulesError("line_breaks.devtools must be a list of tables")
    return ConfirmRules(
        send_taps=send.get("tap", True),  # no tap: asks (fail closed)
        editors=frozenset(_bundle(e, "line_breaks.editors") for e in editors),
        devtools=tuple(_pin(p) for p in pins),
        asks=_asks(data["asks"]) if "asks" in data else Asks(),
    )


def load_rules(path: Path) -> ConfirmRules:
    """Test hook: parse a rules file at an explicit path."""
    return parse_rules(Path(path).read_text(encoding="utf-8"))


@functools.cache
def default_rules() -> ConfirmRules:
    """The shipped rules, read once per process. The send tap and the ADR 0067 switches come from the policy
    table (docs/policy.md, rules/policy.toml), not from this file: a cell that asks is a switch that is on."""
    text = importlib.resources.files("hc.safety.rules").joinpath("confirm.toml").read_text(encoding="utf-8")
    parsed = parse_rules(text)
    if "asks" in tomllib.loads(text) or "tap" in tomllib.loads(text)["send"]:
        raise RulesError("confirm.toml may not hold [asks] or [send] tap: the policy table decides them")
    send_taps, asks = from_policy()
    return ConfirmRules(send_taps=send_taps, editors=parsed.editors, devtools=parsed.devtools, asks=asks)


def from_policy(table: Any = None) -> tuple[bool, Asks]:
    """(send tap, Asks) read from the policy table's cells (hc.safety.policy)."""
    from hc.safety.policy import Cell, Kind, Situation, default_policy  # policy imports the gate's peers

    t = table if table is not None else default_policy()
    K, S = Kind, Situation

    def asks(kind: Kind, situation: Situation) -> bool:
        return t.cell(kind, situation) in (Cell.ASK, Cell.DENY)

    return asks(K.CLICK, S.SEND_CONTROL), Asks(
        delete=asks(K.CLICK, S.DELETE_CONTROL), quit=asks(K.QUIT, S.ORDINARY),
        high_risk_app=asks(K.CLICK, S.HIGH_RISK_APP), select_all_erase=asks(K.TYPE, S.SELECT_ALL_ERASE),
        unreadable=asks(K.CLICK, S.LONG_NOTE))  # fmt: skip


def _devtools(target: Any, bundle: str, pins: tuple[DevtoolsPin, ...]) -> bool:
    return any(
        p.bundle_id == bundle
        and p.role == target.role
        and p.label == target.label
        and p.subrole == target.subrole
        for p in pins
    )


def line_break_runs(target: Any, bundle_id: object, rules: ConfirmRules) -> bool:
    """Whether a typed line break into `target` (a resolved TargetInfo) in app `bundle_id` just runs."""
    try:
        if (
            target is None
            or type(bundle_id) is not str
            or target.role != "AXTextArea"
            or target.context != "none"
        ):
            return False
        if target.secure is not False:
            return False
        bundle = bundle_id.casefold()
        if bundle in rules.editors:
            return True
        if target.in_web is not True or not is_browser(bundle):
            return False
        pinned = [p for p in rules.devtools if p.bundle_id == bundle]
        return bool(pinned) and not _devtools(target, bundle, tuple(pinned))
    except Exception:
        return False


__all__ = ["ASK_KEYS", "SEND_RULE", "Asks", "ConfirmRules", "DevtoolsPin", "RulesError", "default_rules",
           "from_policy", "line_break_runs",
           "load_rules", "parse_rules"]  # fmt: skip
