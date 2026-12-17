"""Image-support verdicts and the vision refusal (F089, docs/sprints/F089.md section 3; ADR 0013).

An `ImageSupport` is made only here (`_make`, used by `hc.providers.capabilities`): its constructor refuses
every other caller and it can't be changed or copied with changes, so session code can't hand-make a
`supported=True`. `check_request` is what `stream_turn` runs before a provider is asked: a request with
images needs a verdict that says supported for that same job, provider, model and route (the base-URL hash
the adapter carries as `url_hash`, F089 security review), or it is `VisionRefused`. A verdict for one host
can't be spent on another host serving a model of the same name. Unknown counts as not supported.

`VisionRefused` is not a `ProviderError`, so it is never swallowed as an ordinary provider failure; its
message is a fixed template naming only the job, provider and model (validated names).
"""

import re

from hc.core.printable import safe_text
from hc.providers.base import ProviderRequest
from hc.telemetry.timing import PROVIDERS, check_model

__all__ = ["JOBS", "SOURCES", "ImageSupport", "VisionRefused", "check_request"]

JOBS = frozenset({"planner", "decisions"})
SOURCES = frozenset({"config", "provider", "unknown"})
_SOURCE_TEXT = {"config": "routing.toml vision = false", "provider": "provider metadata"}
_HASH = re.compile(r"[0-9a-f]{16}")


class ImageSupport:
    """Whether a job's model takes images, and who said so: `config` (routing.toml), `provider` (its own
    metadata, maybe cached) or `unknown` (counts as not supported)."""

    __slots__ = ("job", "model", "provider", "source", "supported", "url")
    job: str
    provider: str
    model: str
    url: str  # the route's base-URL hash (hc.providers.base.url_hash)
    supported: bool
    source: str

    def __init__(self, *_: object, **__: object) -> None:
        raise TypeError("ImageSupport is made only by hc.providers.capabilities")

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("ImageSupport is read-only")

    def __repr__(self) -> str:
        return (f"ImageSupport(job={self.job!r}, provider={self.provider!r}, model={self.model!r}, "
                f"url={self.url!r}, supported={self.supported}, source={self.source!r})")  # fmt: skip


def _make(job: str, provider: str, model: str, url: str, supported: bool, source: str) -> ImageSupport:
    if job not in JOBS or provider not in PROVIDERS or source not in SOURCES or type(supported) is not bool:
        raise ValueError("bad image-support verdict")
    if type(url) is not str or not _HASH.fullmatch(url):
        raise ValueError("bad image-support verdict")
    check_model(model)
    verdict = object.__new__(ImageSupport)
    for name, value in (("job", job), ("provider", provider), ("model", model), ("url", url),
                        ("supported", supported), ("source", source)):  # fmt: skip
        object.__setattr__(verdict, name, value)
    return verdict


class VisionRefused(Exception):
    """A vision job refused before any image is captured or sent. `str()` is the fixed message."""

    def __init__(self, *, job: str | None, provider: str, model: str, source: str) -> None:
        if (job is not None and job not in JOBS) or provider not in PROVIDERS or source not in SOURCES:
            raise ValueError("bad vision refusal")
        check_model(model)
        self.job, self.provider, self.model, self.source = job, provider, model, source
        super().__init__(_message(job, provider, model, source))


def _message(job: str | None, provider: str, model: str, source: str) -> str:
    who = f"({safe_text(provider, 40)} {safe_text(model, 100)})"
    if job is None:
        return f"vision refused: no image-support check was made for the model {who}."
    if source == "unknown":
        return (f"vision refused: the {job} model {who} hasn't declared image support. If it takes images, "
                f"set vision = true in [{job}] in routing.toml.")  # fmt: skip
    return f"vision refused: the {job} model {who} is text-only ({_SOURCE_TEXT[source]})."


def check_request(request: ProviderRequest, provider: str, route_url: object, job: str | None,
                  support: ImageSupport | None) -> None:  # fmt: skip
    """Raise VisionRefused unless a request with images has a supported verdict for exactly this job,
    provider, model and route. `route_url` is the provider's own `url_hash` (None for one without a route)."""
    if not request.images:
        return
    matches = (type(support) is ImageSupport and type(route_url) is str and job is not None
               and (support.job, support.provider, support.model, support.url)
               == (job, provider, request.model, route_url))  # fmt: skip
    if matches and support is not None and support.supported:
        return
    if matches and support is not None:
        raise VisionRefused(job=support.job, provider=provider, model=request.model, source=support.source)
    raise VisionRefused(job=None, provider=provider, model=request.model, source="unknown")
