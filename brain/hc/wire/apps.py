"""F191 (protocol v1.12, ADR 0061): the app catalog request and its answer.

`apps` (brain -> client, agent-scoped): `private_app` is always null from the brain (it never asks in Private
mode); a request naming an app latches the client's Private mode latch and is refused, like `observe`.
`apps_result` (client -> brain, same agent): `listed` with at most 2,000 entries, or `refused/private_mode`
with none. Names are untrusted and unrestricted on the wire (one bad name must not void the catalog): the
brain scrubs them (hc.core.catalog). No paths, icons or versions. Reprs print counts only (names and bundle
ids are personal data: spec S-3a).
"""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from hc.wire.common import BundleId, MessageId, Pid, Unique, Wire

MAX_APPS = 2000
MAX_PIDS = 16
NAME_MAX = 128

AppName = Annotated[str, StringConstraints(max_length=NAME_MAX)]


class AppsBody(Wire):
    private_app: BundleId | None


class CatalogEntry(Wire):
    """One app: a bundle installed under LaunchTrust's roots, running as a regular app, or both."""

    bundle_id: Annotated[BundleId, Field(repr=False)]
    name: Annotated[AppName | None, Field(repr=False)]
    pids: Annotated[list[Pid], Field(max_length=MAX_PIDS), Unique, Field(repr=False)]
    installed: bool

    @model_validator(mode="after")
    def _listed_for_a_reason(self) -> Self:
        if not self.installed and not self.pids:
            raise ValueError("an entry that is not installed must be running")
        return self

    def __repr__(self) -> str:
        return f"CatalogEntry(installed={self.installed}, pids={len(self.pids)})"

    __str__ = __repr__


class AppsResultBody(Wire):
    reply_to: MessageId
    status: Literal["listed", "refused"]
    reason: Literal["private_mode"] | None
    truncated: bool
    apps: Annotated[list[CatalogEntry], Field(max_length=MAX_APPS)]

    @model_validator(mode="after")
    def _refused_is_empty(self) -> Self:
        if (self.status == "refused") != (self.reason is not None):
            raise ValueError("reason is required when refused and only then")
        if self.status == "refused" and (self.apps or self.truncated):
            raise ValueError("a refused answer lists nothing")
        return self

    def __repr__(self) -> str:
        return f"AppsResultBody(status={self.status}, apps={len(self.apps)}, truncated={self.truncated})"

    __str__ = __repr__
