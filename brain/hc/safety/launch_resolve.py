"""The one launch resolver (F192 D2, spec S-3a, ADR 0061): a planner `launch "<app>"` name against the task's
app catalog, exact tiers only. Pure and total: it never raises (Rev 1 R5).

Steps, first match wins:
1. not a str, blank, or a name `scrub_name` refuses (control, format, bidi, zero-width, unassigned,
   default-ignorable, extra blank): HIDDEN;
2. the folded name is a pinned never-name (hc.safety.launch_rules): NEVER_SELF / NEVER_SYSTEM, no lookup;
3. a bundle-id-shaped name on or under a self prefix, a self bundle id or a system-security bundle (dot
   boundary, casefolded): NEVER_SELF / NEVER_SYSTEM, in the catalog or not;
4. a look-alike name (hc.safety.lookalike): LOOKALIKE;
5. candidates: the union (keyed by exact bundle id) of `by_bundle_fold`, `named` and `by_last_component`.
   No substring, prefix or fuzzy tier; a union, so an app *named* like another's bundle id never shadows it;
6. a candidate that is self (casefolded id, self prefix, or a pid in `self_pids`) or system-security:
   NEVER_SELF / NEVER_SYSTEM (a never-allowed app is never offered in a question);
6a. (Rev 1 R4) a well-known name with any candidate outside its pinned bundle ids: LOOKALIKE;
7. none: UNKNOWN; two or more distinct bundle ids: AMBIGUOUS (sorted by UTF-8 bytes); one: ONE;
7a. (Rev 1 R2) a truncated catalog resolves to ONE only through a unique bundle-id hit; any other hit is
   TRUNCATED (an app the listing left out may share the name).
An error in steps 4-7 is LOOKALIKE (fail closed). The resolved app keeps its exact bundle id; every rule
comparison here is casefolded.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from hc.core.catalog import AppCatalog, CatalogApp, fold, scrub_name
from hc.safety import lookalike
from hc.safety.launch_rules import LaunchRules

_BUNDLE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")


class Kind(StrEnum):
    ONE = "one"
    AMBIGUOUS = "ambiguous"
    TRUNCATED = "truncated"
    UNKNOWN = "unknown"
    LOOKALIKE = "lookalike"
    HIDDEN = "hidden"
    NEVER_SELF = "never_self"
    NEVER_SYSTEM = "never_system"


REASONS = {
    Kind.AMBIGUOUS: "launch-ambiguous",
    Kind.TRUNCATED: "launch-truncated",
    Kind.UNKNOWN: "launch-unknown",
    Kind.LOOKALIKE: "launch-lookalike",
    Kind.HIDDEN: "launch-hidden-char",
    Kind.NEVER_SELF: "launch-never-name",
    Kind.NEVER_SYSTEM: "launch-never-name",
}


@dataclass(frozen=True, slots=True)
class Resolution:
    kind: Kind
    app: CatalogApp | None = None
    candidates: tuple[CatalogApp, ...] = ()


@dataclass(frozen=True, slots=True)
class Never:
    """What is never opened, beyond the pinned names: hard-deny's lists and this context's own processes."""

    self_prefixes: tuple[str, ...]  # casefolded
    system_bundles: frozenset[str]  # casefolded
    self_ids: frozenset[str] = frozenset()  # casefolded
    self_pids: frozenset[int] = frozenset()


def under(bundle: str, ids: Iterable[str]) -> bool:
    """bundle (casefolded) is one of ids, or nested under one on a dot boundary."""
    return any(bundle == i or bundle.startswith(i + ".") for i in ids)


def _never_id(bundle: str, never: Never) -> Kind | None:
    folded = bundle.casefold()
    if folded in never.self_ids or under(folded, never.self_prefixes):
        return Kind.NEVER_SELF
    if under(folded, never.system_bundles):
        return Kind.NEVER_SYSTEM
    return None


def _bundle_shaped(name: str) -> bool:
    return 0 < len(name) <= 255 and "." in name and set(name) <= _BUNDLE_CHARS


def resolve(name: object, catalog: AppCatalog, rules: LaunchRules, never: Never) -> Resolution:
    if type(name) is not str or not name.strip() or scrub_name(name) is None:
        return Resolution(Kind.HIDDEN)
    key = fold(name)
    if key in rules.never_self:
        return Resolution(Kind.NEVER_SELF)
    if key in rules.never_system:
        return Resolution(Kind.NEVER_SYSTEM)
    if _bundle_shaped(name):
        kind = _never_id(name, never)
        if kind is not None:
            return Resolution(kind)
    try:
        return _resolve(name, key, catalog, rules, never)
    except Exception:
        return Resolution(Kind.LOOKALIKE)  # Rev 1 R5: an error in the look-alike or index step fails closed


def _resolve(name: str, key: str, catalog: AppCatalog, rules: LaunchRules, never: Never) -> Resolution:
    if lookalike.is_lookalike(name, catalog, rules):
        return Resolution(Kind.LOOKALIKE)
    by_id = catalog.by_bundle_fold(name)
    found: dict[str, CatalogApp] = {}
    for app in (*by_id, *catalog.named(name), *catalog.by_last_component(name)):
        found.setdefault(app.bundle_id, app)
    candidates = tuple(sorted(found.values(), key=lambda a: a.bundle_id.encode("utf-8")))
    for app in candidates:
        kind = _never_id(app.bundle_id, never)
        if kind is None and any(pid in never.self_pids for pid in app.pids):
            kind = Kind.NEVER_SELF
        if kind is not None:
            return Resolution(kind)
    expected = rules.well_known.get(key)
    if expected is not None and any(app.bundle_id.casefold() not in expected for app in candidates):
        return Resolution(Kind.LOOKALIKE)
    if not candidates:
        return Resolution(Kind.UNKNOWN)
    if catalog.truncated and not (len(by_id) == 1 and len(candidates) == 1):
        return Resolution(Kind.TRUNCATED, candidates=candidates)
    if len(candidates) > 1:
        return Resolution(Kind.AMBIGUOUS, candidates=candidates)
    return Resolution(Kind.ONE, candidates[0], candidates)
