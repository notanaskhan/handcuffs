"""The action policy table (docs/policy.md, ADR 0074; human plan 2026-12-23): action kind x situation ->
allow / ask / deny, with the rule id the gate reports.

`rules/policy.toml` is read once per process into a frozen PolicyTable and never written. The loader refuses
a file that leaves a cell empty, names an unknown kind or situation, or lowers a pinned floor (DENY_FLOOR,
ASK_FLOOR below: code, not data, so no edit to the file can make a secure field, a password manager, a
system-security app, handcuffs itself, a look-alike name, a permission prompt, a CAPTCHA or the payment step
anything but deny, or a send, a spend or an unsaved-work quit anything but ask).

Who reads it:
- hc.safety.policy_stage.PolicyStage decides the rows no older stage owns (password managers, permission
  prompts, CAPTCHAs, the payment step, unsaved work) straight from the table.
- hc.safety.confirm_rules.default_rules() takes the send tap and the ADR 0067 switches (delete, quit,
  high-risk apps, select-all-erase, long notes) from the table's cells instead of `[asks]` switches.
- The older detector stages (hard-deny, always-confirm, name floor, search Return) keep their own code; the
  matrix test (tests/unit/safety/test_policy_matrix.py) runs every cell through the real gate and fails
  when a stage and the table disagree.

Kinds: `kind_of(action)` names the kind of a line action; `CU_KINDS` maps the computer-use toolset members and
our extra tools to kinds. A computer-use member can only raise what the base action's kind decides
(`decide` takes the strictest of the kinds it is given), so a mislabelled member can never lower an outcome.
"""

import functools
import importlib.resources
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from hc.core.action import Action
from hc.safety.gate import RULE_ID, Outcome
from hc.safety.rule_error import RulesError


class Kind(StrEnum):
    OPEN_APP = "open_app"
    OPEN_URL = "open_url"
    SPOTLIGHT = "spotlight"
    SWITCH_APP = "switch_app"
    CLICK = "click"
    SECONDARY_CLICK = "secondary_click"
    DRAG = "drag"
    SCROLL = "scroll"
    TYPE = "type"
    KEY = "key"
    SHORTCUT = "shortcut"
    RETURN = "return"
    ESCAPE = "escape"
    CLOSE = "close"
    QUIT = "quit"
    MEDIA_KEY = "media_key"
    WINDOW = "window"  # ADR 0078: arranging an app's windows (full screen, minimize, tile, other display)
    READ = "read"
    # file-tools (ADR 0079): the `files` tool's operations, by effect
    FILE_READ = "file_read"  # list, reveal (and the read-only stat before a gated change)
    FILE_OPEN = "file_open"  # open a file with its app
    FILE_CHANGE = "file_change"  # new_folder, move, rename, zip, screenshot
    FILE_TRASH = "file_trash"  # move to the Trash (never a permanent delete)
    # integrations (ADR 0085): the calendar, reminders and contacts capabilities, by effect
    CALENDAR_READ = "calendar_read"  # list events (and the read-only stat before a change)
    CALENDAR_CHANGE = "calendar_change"  # create, move, delete one event
    REMINDERS_READ = "reminders_read"
    REMINDERS_CHANGE = "reminders_change"  # create, complete
    CONTACTS_READ = "contacts_read"  # resolve a name (read-only)


class Situation(StrEnum):
    ORDINARY = "ordinary"
    EDITOR_TEXT = "editor_text"
    SEARCH_FIELD = "search_field"
    SEND_CONTROL = "send_control"
    SPEND_CONTROL = "spend_control"
    SECURE_FIELD = "secure_field"
    NO_ELEMENT = "no_element"
    UNREADABLE = "unreadable"
    LONG_NOTE = "long_note"
    DELETE_CONTROL = "delete_control"
    HIGH_RISK_APP = "high_risk_app"
    SELECT_ALL_ERASE = "select_all_erase"
    PASSWORD_MANAGER = "password_manager"
    SYSTEM_SECURITY = "system_security"
    SELF_APP = "self_app"
    LOOKALIKE = "lookalike"
    PERMISSION_PROMPT = "permission_prompt"
    GRANT_CONTROL = "grant_control"
    CAPTCHA = "captcha"
    PAYMENT_STEP = "payment_step"
    UNSAVED_WORK = "unsaved_work"
    FILE_OVERWRITE = "file_overwrite"  # ADR 0079: a move or rename onto an existing item
    TRASH_FEW = "trash_few"  # ADR 0081: a files trash of at most TRASH_FEW_MAX items in all (undo kept)


class Cell(StrEnum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"
    NA = "na"  # the situation can't arise for this kind


K, S = Kind, Situation
_PRESS = frozenset({K.CLICK, K.SECONDARY_CLICK, K.DRAG})
_ACTS = _PRESS | {K.TYPE, K.RETURN}
# Code, not data: the loader refuses a table whose cell is weaker than these.
DENY_FLOOR: Mapping[Situation, frozenset[Kind]] = MappingProxyType({
    S.SECURE_FIELD: _ACTS | {K.KEY}, S.NO_ELEMENT: frozenset({K.TYPE, K.RETURN, K.KEY}),
    S.PASSWORD_MANAGER: frozenset(Kind),
    S.SYSTEM_SECURITY: frozenset(Kind), S.SELF_APP: frozenset(Kind), S.LOOKALIKE: frozenset({K.OPEN_APP}),
    S.PERMISSION_PROMPT: _ACTS, S.CAPTCHA: _ACTS, S.PAYMENT_STEP: _ACTS,
})  # fmt: skip
ASK_FLOOR: Mapping[Situation, frozenset[Kind]] = MappingProxyType({
    # ADR 0085: changing an event others are invited to notifies them: the send row (the session's send
    # setting, ADR 0084, may still let it run: hc.safety.policy_stage)
    S.SEND_CONTROL: _PRESS | {K.RETURN, K.CALENDAR_CHANGE}, S.SPEND_CONTROL: _PRESS | {K.RETURN},
    S.UNSAVED_WORK: frozenset({K.QUIT}), S.UNREADABLE: _PRESS,
    # ADR 0079 (human 2026-12-23): trashing files, an overwrite and opening an app / installer / script ask
    # ADR 0085 (security pass): more than 3 calendar deletes in one task ask
    S.DELETE_CONTROL: frozenset({K.FILE_TRASH, K.CALENDAR_CHANGE}),
    S.FILE_OVERWRITE: frozenset({K.FILE_CHANGE}),
    S.GRANT_CONTROL: frozenset({K.FILE_OPEN}), S.ORDINARY: frozenset({K.FILE_TRASH}),
})  # fmt: skip
_RANK = {Cell.NA: 0, Cell.ALLOW: 0, Cell.ASK: 1, Cell.DENY: 2}
GATE_OUTCOME = {Cell.NA: Outcome.ALLOW, Cell.ALLOW: Outcome.ALLOW, Cell.ASK: Outcome.CONFIRM_MUST,
                Cell.DENY: Outcome.DENY}  # fmt: skip
ORDINARY_ID = "policy.ordinary"  # the ordinary row's id (allow only)
SEARCH_ID = "policy.search"  # the search row's id (allow only)
DENY_PASSWORD_MANAGER, DENY_PERMISSION_PROMPT = "deny.password_manager", "deny.permission_prompt"
DENY_CAPTCHA, DENY_PAYMENT_STEP = "deny.captcha", "deny.payment_step"
OVERWRITE_ID = "always_confirm.overwrite"  # ADR 0079: a file move or rename onto an existing item
TRASH_FEW_ID = "policy.trash_few"  # ADR 0081: a small trash just runs (allow only)
DELETES_FREE = 3  # ADR 0085: integration deletes in one task that just run; the next ones ask
TRASH_FEW_MAX = 10  # items in all, folders' contents included (general-agent.md § 7: more needs a yes)
POLICY_IDS = frozenset({ORDINARY_ID, SEARCH_ID, DENY_PASSWORD_MANAGER, DENY_PERMISSION_PROMPT, DENY_CAPTCHA,
                        DENY_PAYMENT_STEP, OVERWRITE_ID, TRASH_FEW_ID})  # fmt: skip  # this table's own ids
_ROW_KEYS = frozenset({"id", "also", "title", "facts", "allow", "ask", "deny", "na", "rest", "notes"})


@dataclass(frozen=True, slots=True)
class Row:
    situation: Situation
    rule_id: str
    also: tuple[str, ...]
    title: str
    facts: str
    cells: Mapping[Kind, Cell]
    notes: Mapping[Kind, str]


@dataclass(frozen=True, slots=True)
class PolicyTable:
    kinds: tuple[Kind, ...]  # the file's order (the rendered matrix's columns)
    rows: Mapping[Situation, Row]
    cross_cutting: Mapping[str, str]

    def cell(self, kind: Kind, situation: Situation) -> Cell:
        return self.rows[situation].cells[kind]

    def rule_ids(self) -> frozenset[str]:
        """Every id the table names: each row's id and `also` ids, and the cross-cutting ids."""
        ids = {r.rule_id for r in self.rows.values()} | {a for r in self.rows.values() for a in r.also}
        return frozenset(ids | set(self.cross_cutting))


@dataclass(frozen=True, slots=True)
class Verdict:
    """The table's answer: the gate outcome, the deciding rule ids and our own reasons (no screen text)."""

    outcome: Outcome
    rule_ids: tuple[str, ...]
    reasons: tuple[str, ...]


def _strings(value: object, where: str) -> list[str]:
    if not isinstance(value, list) or not all(type(v) is str and v for v in value):
        raise RulesError(f"{where} must be a list of strings")
    return value


def _kinds(value: object, where: str) -> list[Kind]:
    names = _strings(value, where)
    try:
        return [Kind(n) for n in names]
    except ValueError:
        raise RulesError(f"{where} names an unknown kind") from None


def _row(name: str, table: object) -> Row:
    try:
        situation = Situation(name)
    except ValueError:
        raise RulesError(f"[situation.{name}] is not a known situation") from None
    if not isinstance(table, dict) or not {"id", "title", "facts", "rest"} <= set(table) <= _ROW_KEYS:
        raise RulesError(f"[situation.{name}] needs id, title, facts and rest (and only the row keys)")
    rule_id, also = table["id"], _strings(table.get("also", []), f"{name}.also")
    if type(rule_id) is not str or not all(RULE_ID.fullmatch(i) for i in (rule_id, *also)):
        raise RulesError(f"[situation.{name}] ids must be rule ids")
    try:
        rest = Cell(table["rest"])
    except ValueError:
        raise RulesError(f"[situation.{name}] rest must be allow, ask, deny or na") from None
    cells: dict[Kind, Cell] = {}
    for outcome in (Cell.ALLOW, Cell.ASK, Cell.DENY, Cell.NA):
        for kind in _kinds(table.get(outcome.value, []), f"{name}.{outcome.value}"):
            if kind in cells:
                raise RulesError(f"[situation.{name}] lists {kind} twice")
            cells[kind] = outcome
    notes = table.get("notes", {})
    if not isinstance(notes, dict) or not all(type(v) is str for v in notes.values()):
        raise RulesError(f"[situation.{name}.notes] must map kinds to strings")
    for key in (str(k) for k in notes):
        if key not in Kind.__members__.values():
            raise RulesError(f"[situation.{name}.notes] names an unknown kind")
    full = {k: cells.get(k, rest) for k in Kind}
    for kind in DENY_FLOOR.get(situation, frozenset()):
        if full[kind] is not Cell.DENY:
            raise RulesError(f"{name} x {kind} is pinned to deny (policy floor)")
    for kind in ASK_FLOOR.get(situation, frozenset()):
        if _RANK[full[kind]] < _RANK[Cell.ASK]:
            raise RulesError(f"{name} x {kind} is pinned to ask or deny (policy floor)")
    return Row(situation, rule_id, tuple(also), str(table["title"]), str(table["facts"]),
               MappingProxyType(full), MappingProxyType({Kind(k): v for k, v in notes.items()}))  # fmt: skip


def parse_policy(text: str) -> PolicyTable:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise RulesError("policy file is not valid TOML") from None
    if set(data) != {"version", "kinds", "situation", "cross_cutting"} or data["version"] != 1:
        raise RulesError("policy file must have version = 1, kinds, [situation.*] and [cross_cutting]")
    kinds = tuple(_kinds(data["kinds"], "kinds"))
    if sorted(kinds) != sorted(Kind) or len(kinds) != len(Kind):
        raise RulesError("kinds must list every kind exactly once")
    situations = data["situation"]
    if not isinstance(situations, dict) or set(situations) != {s.value for s in Situation}:
        raise RulesError("the policy file must have exactly one [situation.X] per situation")
    rows = {Situation(n): _row(n, t) for n, t in situations.items()}
    cross = data["cross_cutting"]
    if not isinstance(cross, dict) or not all(
        RULE_ID.fullmatch(k) and type(v) is str for k, v in cross.items()
    ):
        raise RulesError("[cross_cutting] must map rule ids to strings")
    return PolicyTable(kinds, MappingProxyType(rows), MappingProxyType(dict(cross)))


def read_policy_text() -> str:
    return importlib.resources.files("hc.safety.rules").joinpath("policy.toml").read_text(encoding="utf-8")


@functools.cache
def default_policy() -> PolicyTable:
    """The shipped table, read once per process."""
    return parse_policy(read_policy_text())


def decide(kinds: Iterable[Kind], situations: Iterable[Situation],
           table: PolicyTable | None = None) -> Verdict:  # fmt: skip
    """The strictest cell over every (kind, situation) pair. No situation is the ordinary row."""
    table = table if table is not None else default_policy()
    kinds_, found = tuple(dict.fromkeys(kinds)), tuple(dict.fromkeys(situations)) or (S.ORDINARY,)
    if not kinds_:
        raise ValueError("decide needs at least one kind")
    cells = [(table.cell(k, s), table.rows[s].rule_id, k, s) for k in kinds_ for s in found]
    worst = max(_RANK[c] for c, *_ in cells)
    deciding = [(c, rid, k, s) for c, rid, k, s in cells if _RANK[c] == worst and c not in (Cell.NA,)]
    if worst == 0:
        return Verdict(Outcome.ALLOW, (), ())
    outcome = GATE_OUTCOME[deciding[0][0]]
    ids = tuple(dict.fromkeys(rid for _, rid, _, _ in deciding))
    reasons = tuple(
        dict.fromkeys(r for _, _, k, s in deciding for r in (f"policy:{s.value}", f"kind:{k.value}"))
    )
    return Verdict(outcome, ids, reasons)


# Computer-use toolset members (computer_toolset_20260801, docs read 2026-12-23) and our extra tools.
CU_KINDS: Mapping[str, Kind] = MappingProxyType({
    "left_click": K.CLICK, "left_mouse_down": K.CLICK, "left_mouse_up": K.CLICK,
    "double_click": K.SECONDARY_CLICK, "triple_click": K.SECONDARY_CLICK, "right_click": K.SECONDARY_CLICK,
    "middle_click": K.SECONDARY_CLICK, "left_click_drag": K.DRAG, "scroll": K.SCROLL, "type": K.TYPE,
    "paste": K.TYPE, "key": K.KEY, "hold_key": K.KEY, "launch": K.OPEN_APP, "open_url": K.OPEN_URL,
    "spotlight": K.SPOTLIGHT, "space_left": K.SWITCH_APP, "space_right": K.SWITCH_APP, "media": K.MEDIA_KEY,
    "window": K.WINDOW, "screenshot": K.READ, "zoom": K.READ, "wait": K.READ, "cursor_position": K.READ,
    "mouse_move": K.READ,
    # file-tools (ADR 0079): the `files` tool, by action (the view names the member `files.<action>`)
    "files.list": K.FILE_READ, "files.reveal": K.FILE_READ, "files.stat": K.FILE_READ,
    "files.open": K.FILE_OPEN, "files.new_folder": K.FILE_CHANGE, "files.move": K.FILE_CHANGE,
    "files.rename": K.FILE_CHANGE, "files.zip": K.FILE_CHANGE, "files.screenshot": K.FILE_CHANGE,
    "files.put_back": K.FILE_CHANGE,  # fix-actions (v1.33): an undo's way back out of the Trash
    "files.trash": K.FILE_TRASH,
    # integrations (ADR 0085): the view names the member `<capability>.<op>`
    "calendar.list": K.CALENDAR_READ, "calendar.stat": K.CALENDAR_READ, "calendar.create": K.CALENDAR_CHANGE,
    "calendar.move": K.CALENDAR_CHANGE, "calendar.delete": K.CALENDAR_CHANGE,
    "reminders.list": K.REMINDERS_READ, "reminders.stat": K.REMINDERS_READ,
    "reminders.create": K.REMINDERS_CHANGE,
    "reminders.complete": K.REMINDERS_CHANGE, "contacts.resolve": K.CONTACTS_READ,
    # live map (v1.25): the view names the member `map.<kind>` (hc.cu.map_view)
    "map.click": K.CLICK, "map.focus": K.CLICK, "map.type": K.TYPE, "map.key": K.KEY, "map.read": K.READ,
    "map.choose": K.CLICK, "map.set": K.CLICK,  # v1.28 forms
    "map.append": K.TYPE,  # v1.32
    "map.slide": K.CLICK, "map.hover": K.READ, "map.drag": K.DRAG,  # v1.29 (as vision mouse_move / drag)
})  # fmt: skip


def kind_of(action: Action) -> Kind:
    """The base kind of a line action, from its verb and args (hc.safety.policy_kinds holds the reading)."""
    from hc.safety.policy_kinds import base_kind  # policy_kinds imports this module

    return base_kind(action)


def kinds_of(action: Action, resolver: object) -> tuple[Kind, ...]:
    """The kinds of a line action read with the resolver: a tap the classifier calls a close or a quit is a
    click and that kind (the strictest wins in `decide`)."""
    from hc.safety.policy_kinds import press_kinds

    return press_kinds(action, resolver)


def cell_outcome(kind: Kind, situation: Situation, table: PolicyTable | None = None) -> Cell:
    return (table if table is not None else default_policy()).cell(kind, situation)


__all__ = [
    "ASK_FLOOR",
    "CU_KINDS",
    "DENY_FLOOR",
    "GATE_OUTCOME",
    "Cell",
    "Kind",
    "PolicyTable",
    "Row",
    "Situation",
    "Verdict",
    "cell_outcome",
    "decide",
    "default_policy",
    "kind_of",
    "kinds_of",
    "parse_policy",
]
