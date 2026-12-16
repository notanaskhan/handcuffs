"""Target app resolution: a spoken/typed app name or bundle id -> one running app (plan.md section 5.1).

Tiers, first hit wins: exact bundle id, exact name, exact last bundle-id component, then substring. Both
sides are NFKC-normalised and casefolded ("STRASSE" finds "Straße"; decomposed "Café" finds "café").
App names are untrusted (any installed app), so messages show them escaped and with their pid.
"""

import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from hc.core.refs import AppRef, require

QUERY_MAX = 255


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
