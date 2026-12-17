"""Image-support verdicts and the vision refusal (F089, docs/sprints/F089.md section 3; ADR 0013).

An `ImageSupport` is made only here (`_make`, used by `hc.providers.capabilities`): its constructor refuses
every other caller and it can't be changed or copied with changes, so session code can't hand-make a
`supported=True`. `check_request` is what `stream_turn` runs before a provider is asked: a request with
images needs a verdict that says supported, for that same provider and model, or it is `VisionRefused`.
Unknown counts as not supported (fail closed).

`VisionRefused` is not a `ProviderError`, so it is never swallowed as an ordinary provider failure; its
message is a fixed template naming only the job, provider and model (validated names).
"""

from hc.core.printable import safe_text
from hc.providers.base import ProviderRequest
from hc.telemetry.timing import PROVIDERS, check_model

__all__ = ["JOBS", "SOURCES", "ImageSupport", "VisionRefused", "check_request"]

JOBS = frozenset({"planner", "decisions"})
SOURCES = frozenset({"config", "provider", "unknown"})
_SOURCE_TEXT = {"config": "routing.toml vision = false", "provider": "provider metadata"}
_TOKEN = object()


class ImageSupport:
    """Whether a job's model takes images, and who said so: `config` (routing.toml), `provider` (its own
    metadata, maybe cached) or `unknown` (counts as not supported)."""

    __slots__ = ("job", "model", "provider", "source", "supported")
    job: str
    provider: str
    model: str
    supported: bool
    source: str

    def __init__(self, *_: object, **__: object) -> None:
        raise TypeError("ImageSupport is made only by hc.providers.capabilities")

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("ImageSupport is read-only")

    def __repr__(self) -> str:
        return (f"ImageSupport(job={self.job!r}, provider={self.provider!r}, model={self.model!r}, "
                f"supported={self.supported}, source={self.source!r})")  # fmt: skip


def _make(job: str, provider: str, model: str, supported: bool, source: str) -> ImageSupport:
    if job not in JOBS or provider not in PROVIDERS or source not in SOURCES or type(supported) is not bool:
        raise ValueError("bad image-support verdict")
    check_model(model)
    verdict = object.__new__(ImageSupport)
    for name, value in (("job", job), ("provider", provider), ("model", model), ("supported", supported),
                        ("source", source)):  # fmt: skip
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


def check_request(request: ProviderRequest, provider: str, support: ImageSupport | None) -> None:
    """Raise VisionRefused unless a request with images has a matching supported verdict."""
    if not request.images:
        return
    if (type(support) is ImageSupport and support.supported and support.provider == provider
            and support.model == request.model):  # fmt: skip
        return
    if type(support) is ImageSupport and support.provider == provider and support.model == request.model:
        raise VisionRefused(job=support.job, provider=provider, model=request.model, source=support.source)
    raise VisionRefused(job=None, provider=provider, model=request.model, source="unknown")
