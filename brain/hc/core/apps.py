"""Target app resolution: a spoken/typed app name or bundle id -> one running app (plan.md section 5.1).

Tiers, first hit wins: exact bundle id, exact name, exact last bundle-id component, then substring. Both
sides are NFKC-normalised and casefolded ("STRASSE" finds "Straße"; decomposed "Café" finds "café").
App names are untrusted (any installed app), so messages show them escaped and with their pid.

`known_target()` (F029 Rev 2.1) is the brain-only lookup `hc observe --app` uses before any app is running:
a static table of names -> bundle ids shipped as package data (`data/known_apps.json`, read-only, never
fetched or written), matched exactly or case-folded; a bundle id is also accepted directly.
"""

import functools
import json
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from importlib.resources import files

from hc.core.refs import AppRef, require

QUERY_MAX = 255
_BUNDLE_ID = re.compile(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


@dataclass(frozen=True, slots=True, kw_only=True)
class RunningApp:
    bundle_id: str
    pid: int
    name: str

    def __post_init__(self) -> None:
        AppRef(bundle_id=self.bundle_id, pid=self.pid, name=self.name)  # same validation as the claim key
        require(self.pid, int, "RunningApp.pid")

    def ref(self) -> AppRef:
        return AppRef(bundle_id=self.bundle_id, pid=self.pid, name=self.name)

    def shown(self) -> str:
        return f"{self.name!r} ({self.bundle_id}, pid {self.pid})"


class AppResolutionError(LookupError):
    pass


class AmbiguousApp(AppResolutionError):
    def __init__(self, query: str, candidates: Sequence[RunningApp]) -> None:
        self.query = query
        self.candidates = tuple(sorted(candidates, key=lambda a: (_key(a.name), a.bundle_id, a.pid)))
        listed = ", ".join(a.shown() for a in self.candidates)
        super().__init__(f"{query!r} matches several running apps: {listed}. Say which one.")


class NotRunning(AppResolutionError):
    def __init__(self, query: str) -> None:
        self.query = query
        super().__init__(f"no running app matches {query!r}. To start it: launch {_quoted(query)}")


def _key(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _clean(query: object) -> str:
    require(query, str, "query")
    assert isinstance(query, str)
    text = query.strip(" ")
    if not 1 <= len(text) <= QUERY_MAX:
        raise ValueError(f"app name must be 1-{QUERY_MAX} characters")
    if any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in text):
        raise ValueError("app name contains control or invisible characters")
    return text


def _one(query: str, matches: list[RunningApp]) -> AppRef | None:
    if len(matches) == 1:
        return matches[0].ref()
    if len(matches) > 1:
        raise AmbiguousApp(query, matches)
    return None


def resolve(query: str, running: Sequence[RunningApp]) -> AppRef:
    """Resolve to exactly one running app, or raise AmbiguousApp / NotRunning (both AppResolutionError)."""
    text = _clean(query)
    for app in running:
        require(app, RunningApp, "running app")
    key = _key(text)
    tiers: tuple[Callable[[RunningApp], bool], ...] = (
        lambda a: _key(a.bundle_id) == key,
        lambda a: _key(a.name) == key,
        lambda a: _key(_last(a.bundle_id)) == key,
        lambda a: key in _key(a.name) or key in _key(_last(a.bundle_id)),
    )
    for matches in tiers:
        if (found := _one(text, [a for a in running if matches(a)])) is not None:
            return found
    raise NotRunning(text)


def _last(bundle_id: str) -> str:
    return bundle_id.rsplit(".", 1)[-1]


@dataclass(frozen=True, slots=True, kw_only=True)
class KnownApp:
    name: str
    bundle_id: str

    def __post_init__(self) -> None:
        AppRef(bundle_id=self.bundle_id, pid=None, name=self.name)


@functools.cache
def known_apps() -> tuple[KnownApp, ...]:
    """The static table, loaded once from package data."""
    raw = json.loads(files("hc.core.data").joinpath("known_apps.json").read_text(encoding="utf-8"))
    return tuple(KnownApp(name=entry["name"], bundle_id=entry["bundle_id"]) for entry in raw["apps"])


def known_target(query: object) -> KnownApp | None:
    """A known name (exact, then case-folded), or a bundle id given directly; else None. Never fuzzy."""
    try:
        text = _clean(query)
    except TypeError, ValueError:
        return None
    table = known_apps()
    tiers: tuple[Callable[[KnownApp], bool], ...] = (
        lambda a: a.name == text,
        lambda a: a.name.casefold() == text.casefold(),
    )
    for match in tiers:
        found = [app for app in table if match(app)]
        if len(found) == 1:
            return found[0]
    if not _BUNDLE_ID.fullmatch(text):
        return None
    named = [app for app in table if app.bundle_id == text]
    return named[0] if named else KnownApp(name=text, bundle_id=text)
