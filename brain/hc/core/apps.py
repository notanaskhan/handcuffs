"""Target app resolution: a spoken/typed app name or bundle id -> one running app (plan.md section 5.1).

Exact matches (bundle id, then display name) always win over substring matches. Names are compared with
Unicode casefolding, so "STRASSE" finds "Straße".
"""

import unicodedata
from collections.abc import Sequence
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
        return f"{self.name} ({self.bundle_id})"


class AppResolutionError(LookupError):
    pass


class AmbiguousApp(AppResolutionError):
    def __init__(self, query: str, candidates: Sequence[RunningApp]) -> None:
        self.query = query
        self.candidates = tuple(sorted(candidates, key=lambda a: (a.name.casefold(), a.bundle_id)))
        listed = ", ".join(a.shown() for a in self.candidates)
        super().__init__(f"{query!r} matches several running apps: {listed}. Say which one.")


class NotRunning(AppResolutionError):
    def __init__(self, query: str) -> None:
        self.query = query
        super().__init__(f"no running app matches {query!r}. To start it: launch {_quoted(query)}")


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
    key = text.casefold()
    by_bundle = [a for a in running if a.bundle_id.casefold() == key]
    if (found := _one(text, by_bundle)) is not None:
        return found
    by_name = [a for a in running if a.name.casefold() == key]
    if (found := _one(text, by_name)) is not None:
        return found
    partial = [a for a in running
               if key in a.name.casefold() or key in a.bundle_id.rsplit(".", 1)[-1].casefold()]  # fmt: skip
    if (found := _one(text, partial)) is not None:
        return found
    raise NotRunning(text)
