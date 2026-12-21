"""The task's app catalog (F191, spec S-3a, ADR 0061): an immutable value, no I/O.

Built only by `AppCatalog.from_result` (a `listed` apps_result body; anything else raises, and a duplicate
bundle id raises a fixed message) or `AppCatalog.only` (the task's own target). Names are untrusted: a name
holding a control, format, surrogate, private-use, unassigned or separator character
(`hc.core.printable.ESCAPED_CATEGORIES`), a default-ignorable character or an extra blank
(`hc.core.ignorable`), or nothing but spaces, becomes None; the entry stays, reachable by bundle id only.
Lookups are exact (F192 owns tiers and look-alikes): `by_bundle_id` byte-exact, `named` NFKC + casefold over
scrubbed names, `by_last_component` NFKC + casefold of the bundle id's last component. Reprs give counts only:
names and bundle ids are personal data and never logged (D15).
Unicode data: Python's `unicodedata` as the pinned interpreter ships it (F192 owns the confusables gap).
"""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from hc.core.ignorable import has_ignorable
from hc.core.printable import ESCAPED_CATEGORIES
from hc.core.refs import AppRef

_BUILDER = object()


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


def fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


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

    def by_bundle_id(self, bundle_id: str) -> CatalogApp | None:
        return self._ids.get(bundle_id)

    def named(self, text: str) -> tuple[CatalogApp, ...]:
        return self._names.get(fold(text), ())

    def by_last_component(self, text: str) -> tuple[CatalogApp, ...]:
        return self._lasts.get(fold(text), ())

    def __repr__(self) -> str:
        return f"AppCatalog(apps={len(self.apps)}, truncated={self.truncated})"

    __str__ = __repr__
