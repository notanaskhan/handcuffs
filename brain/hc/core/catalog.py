"""The task's app catalog (F191, spec S-3a, ADR 0061): an immutable value, no I/O.

Built only by `AppCatalog.from_result` (a `listed` apps_result body; anything else raises, and a duplicate
bundle id raises a fixed message) or `AppCatalog.only` (the task's own target). Names are untrusted: a name
holding a control, format, surrogate, private-use, unassigned or separator character
(`hc.core.printable.ESCAPED_CATEGORIES`), a default-ignorable character or an extra blank
(`hc.core.ignorable`), or nothing but spaces, becomes None; the entry stays, reachable by bundle id only.
Lookups are exact (F192, hc.safety.launch_resolve, owns tiers and look-alikes): `by_bundle_id` byte-exact,
`by_bundle_fold` the folded bundle id, `named` the folded scrubbed name, `by_last_component` the folded last
component of the bundle id. `fold` is NFKC + casefold with whitespace stripped and collapsed (F192 Rev 1 R3),
so an NBSP or an ideographic space never splits a match. `of_refs` (F192 D1) is the catalog of a GateContext
that carries none: its allowed apps (one entry per bundle id, pids merged). Reprs give counts only: names and
bundle ids are personal data and never logged (D15).
Unicode data: Python's `unicodedata` as the pinned interpreter ships it (F192 D6 owns the confusables gap).
"""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from hc.core.ignorable import has_ignorable
from hc.core.printable import ESCAPED_CATEGORIES, safe_text
from hc.core.refs import AppRef

_BUILDER = object()
SHOWN_NAME_MAX, BUNDLE_MAX = 40, 255


class _Entry(Protocol):
    @property
    def bundle_id(self) -> str: ...

    @property
    def name(self) -> str | None: ...

    @property
    def pids(self) -> Sequence[int]: ...

    @property
    def installed(self) -> bool: ...


class _Result(Protocol):
    @property
    def status(self) -> str: ...

    @property
    def truncated(self) -> bool: ...

    @property
    def apps(self) -> Sequence[_Entry]: ...


def scrub_name(name: str | None) -> str | None:
    """The name if it is safe to match on, else None (never a "fixed" copy of a hostile name)."""
    if name is None or not name.strip():
        return None
    if name.isascii() and name.isprintable():
        return name  # printable ASCII holds no escaped category and no ignorable character
    if has_ignorable(name):
        return None
    for char in name:
        if unicodedata.category(char) in ESCAPED_CATEGORIES:
            return None
    return name


def shown(app: CatalogApp) -> str:
    """A catalog entry in a printed line (F192 R3): `"<Name>" (<bundle id>)`, the name escaped (quotes too)
    and capped at SHOWN_NAME_MAX; a nameless entry shows its bundle id alone. Never for a log or a span."""
    bundle = safe_text(app.bundle_id, BUNDLE_MAX)
    return bundle if app.name is None else f'"{safe_text(app.name, SHOWN_NAME_MAX)}" ({bundle})'


def fold(text: str) -> str:
    """NFKC + casefold, whitespace stripped and collapsed (ASCII: NFKC is the identity, casefold is lower)."""
    folded = text.lower() if text.isascii() else unicodedata.normalize("NFKC", text).casefold()
    return (
        folded
        if "  " not in folded and folded == folded.strip() and folded.isprintable()
        else (" ".join(folded.split()))
    )


@dataclass(frozen=True, slots=True)
class CatalogApp:
    bundle_id: str
    name: str | None
    pids: tuple[int, ...]
    installed: bool

    def __repr__(self) -> str:
        return f"CatalogApp(installed={self.installed}, pids={len(self.pids)})"

    __str__ = __repr__


@dataclass(frozen=True, slots=True)
class AppCatalog:
    apps: tuple[CatalogApp, ...]
    truncated: bool
    _builder: object = field(default=None, repr=False, compare=False)
    _ids: dict[str, CatalogApp] = field(default_factory=dict, init=False, repr=False, compare=False)
    _names: dict[str, tuple[CatalogApp, ...]] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _lasts: dict[str, tuple[CatalogApp, ...]] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    _folds: dict[str, tuple[CatalogApp, ...]] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if self._builder is not _BUILDER:
            raise TypeError("build an AppCatalog with AppCatalog.from_result or AppCatalog.only")
        names: dict[str, list[CatalogApp]] = {}
        lasts: dict[str, list[CatalogApp]] = {}
        for app in self.apps:
            if app.bundle_id in self._ids:
                raise ValueError("duplicate bundle id in apps_result")
            self._ids[app.bundle_id] = app
            if app.name is not None:
                names.setdefault(fold(app.name), []).append(app)
            lasts.setdefault(fold(app.bundle_id.rsplit(".", 1)[-1]), []).append(app)
        self._names.update({k: tuple(v) for k, v in names.items()})
        self._lasts.update({k: tuple(v) for k, v in lasts.items()})

    @classmethod
    def from_result(cls, body: _Result) -> AppCatalog:
        """A `listed` answer's catalog; a refusal or a duplicate bundle id raises ValueError."""
        if body.status != "listed":
            raise ValueError("only a listed apps_result builds a catalog")
        apps = tuple(
            CatalogApp(e.bundle_id, scrub_name(e.name), tuple(e.pids), e.installed) for e in body.apps
        )
        return cls(apps, body.truncated, _BUILDER)

    @classmethod
    def only(cls, target: AppRef) -> AppCatalog:
        """The task's own target and nothing else (no listing, or Private mode)."""
        pids = (target.pid,) if target.pid is not None else ()
        return cls((CatalogApp(target.bundle_id, scrub_name(target.name), pids, False),), False, _BUILDER)

    @classmethod
    def of_refs(cls, refs: Sequence[AppRef]) -> AppCatalog:
        """The allowed apps as a catalog (F192 D1): one entry per exact bundle id, first name, pids merged."""
        merged: dict[str, CatalogApp] = {}
        for ref in refs:
            pids = (ref.pid,) if ref.pid is not None else ()
            seen = merged.get(ref.bundle_id)
            if seen is None:
                merged[ref.bundle_id] = CatalogApp(ref.bundle_id, scrub_name(ref.name), pids, False)
            elif pids and pids[0] not in seen.pids:
                merged[ref.bundle_id] = CatalogApp(seen.bundle_id, seen.name, (*seen.pids, *pids), False)
        return cls(tuple(merged.values()), False, _BUILDER)

    def by_bundle_id(self, bundle_id: str) -> CatalogApp | None:
        return self._ids.get(bundle_id)

    def by_bundle_fold(self, text: str) -> tuple[CatalogApp, ...]:
        """Built on the first call (only a launch needs it, F192), from the immutable apps; same answer."""
        if not self._folds and self.apps:
            folds: dict[str, list[CatalogApp]] = {}
            for app in self.apps:
                folds.setdefault(fold(app.bundle_id), []).append(app)
            self._folds.update({k: tuple(v) for k, v in folds.items()})
        return self._folds.get(fold(text), ())

    def named(self, text: str) -> tuple[CatalogApp, ...]:
        return self._names.get(fold(text), ())

    def by_last_component(self, text: str) -> tuple[CatalogApp, ...]:
        return self._lasts.get(fold(text), ())

    def __repr__(self) -> str:
        return f"AppCatalog(apps={len(self.apps)}, truncated={self.truncated})"

    __str__ = __repr__
