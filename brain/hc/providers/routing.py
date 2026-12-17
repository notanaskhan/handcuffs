"""Per-job model routing (F088, docs/sprints/F088.md rev 2; F095 speech).

`load_routing()` reads `~/Library/Application Support/handcuffs/routing.toml` once (`routing_file`) and
validates it strictly (`routing_config`): every problem is a `RoutingError` at start-up, never mid-task.
`Router` then builds and caches one adapter per model job, and one for an HTTP `[stt]` route, so after a
successful load `provider_for` can't raise a config error and F090 can keep each job's connection warm.

`labels()` is the human-readable summary ("planner: cloud (anthropic), decisions: local (ollama),
speech: local"). `model_destinations()` are the planner and decisions hosts (the "Sent to ..." sentence and
`hc check`'s disclosure); `speech_destination(private=)` is the `[stt]` host when speech would leave this Mac
(None in Private mode); `destinations()` is every host anything may go to. None of them ever holds a URL,
path, port, key or key env name: only job names, provider names and bare hosts. A host other than the
provider's usual one is labelled "custom host" and always listed.

F095 rev 2 item 2: `stt()` hands out the `[stt]` route and its adapter as one sealed `SpeechRoute`, which
only the Router can make, so `hc.audio.stt.transcribe_utterance` judges Private mode on the pair that will
actually be used.
"""

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Literal, overload

import httpx

from hc.core.clock import Clock
from hc.providers.anthropic import AnthropicConfig, AnthropicProvider
from hc.providers.base import Provider
from hc.providers.gemini import GeminiConfig, GeminiProvider
from hc.providers.openai_compat import OpenAICompatConfig, OpenAICompatProvider
from hc.providers.pool import check_client
from hc.providers.routing_config import (
    JOBS,
    AdapterConfig,
    JobRoute,
    OnDeviceSTT,
    RoutingConfig,
    parse_routing,
)
from hc.providers.routing_file import DEFAULT_PATH, FileAccess, RoutingError, StatLike, read_config
from hc.providers.stt import SttProvider
from hc.providers.stt_openai import OpenAISttProvider

__all__ = ["DEFAULT_PATH", "JOBS", "ClientFactory", "FileAccess", "JobRoute", "OnDeviceSTT", "Router",
           "RoutingConfig", "RoutingError", "SpeechRoute", "StatLike", "load_router",
           "load_routing"]  # fmt: skip

type ClientFactory = Callable[[str, JobRoute], httpx.AsyncClient | None]
_LABELS = (("planner", "planner"), ("decisions", "decisions"))
_ISSUED = object()  # only the Router passes it, so only the Router makes a SpeechRoute


class SpeechRoute:
    """The `[stt]` route and the adapter built from it, issued together by the Router. Immutable."""

    __slots__ = ("provider", "route")
    route: JobRoute
    provider: SttProvider

    def __init__(self, route: JobRoute, provider: SttProvider, *, _issued: object = None) -> None:
        if _issued is not _ISSUED:
            raise TypeError("a SpeechRoute is issued only by the Router")
        object.__setattr__(self, "route", route)
        object.__setattr__(self, "provider", provider)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a SpeechRoute is immutable")

    def __repr__(self) -> str:
        return f"SpeechRoute(provider={self.route.provider_name!r}, model={self.route.model!r})"


def load_routing(path: Path | None = None, *, access: FileAccess | None = None) -> RoutingConfig:
    """The validated config. `path` and `access` are for tests; the app always uses DEFAULT_PATH."""
    return parse_routing(read_config(DEFAULT_PATH if path is None else path, access or FileAccess()))


def load_router(path: Path | None = None, *, clock: Clock, client_factory: ClientFactory | None = None,
                access: FileAccess | None = None) -> Router:  # fmt: skip
    return Router(load_routing(path, access=access), clock=clock, client_factory=client_factory)


class Router:
    """One adapter per model job (and per HTTP `[stt]` route), built from the validated config and reused.

    `client_factory(job, route)` may hand each adapter a shared client: in the app `ClientPool.
    client_factory` (F090, warm keep-alive clients). Any client it returns must be one the pool issued, with
    safe settings (`pool.check_client`), or construction fails with ValueError. Without a factory each
    adapter makes its own client per call.
    """

    def __init__(self, config: RoutingConfig, *, clock: Clock,
                 client_factory: ClientFactory | None = None) -> None:  # fmt: skip
        if not isinstance(config, RoutingConfig):
            raise TypeError("Router needs a RoutingConfig")
        self._config = config
        self._providers: dict[str, Provider] = {}
        self._speech: SpeechRoute | OnDeviceSTT = OnDeviceSTT()
        for job in ("planner", "decisions"):
            route = config.route(job)
            if route is not None and route.adapter_config is not None:
                client = _client(client_factory, job, route)
                self._providers[job] = _adapter(route.adapter_config, clock, client)
        stt = config.route("stt")
        if stt is not None and stt.stt_config is not None:
            client = _client(client_factory, "stt", stt)
            adapter = OpenAISttProvider(stt.stt_config, clock=clock, client=client)
            self._speech = SpeechRoute(stt, adapter, _issued=_ISSUED)

    @property
    def config(self) -> RoutingConfig:
        return self._config

    @overload
    def provider_for(self, job: Literal["planner"]) -> Provider: ...
    @overload
    def provider_for(self, job: Literal["decisions"]) -> Provider | None: ...
    @overload
    def provider_for(self, job: Literal["stt"]) -> OnDeviceSTT: ...

    def provider_for(self, job: str) -> Provider | OnDeviceSTT | None:
        """The cached adapter; `None` for absent decisions (heuristics); the marker for on-device speech.
        An HTTP `[stt]` adapter is never handed out here (F095 security MEDIUM): only inside `stt()`'s sealed
        pair, so `transcribe_utterance`'s checks can't be skipped."""
        if job not in JOBS:
            raise ValueError("unknown job (known: planner, decisions, stt)")
        if job == "stt":
            if not isinstance(self._speech, OnDeviceSTT):
                raise ValueError("speech goes through Router.stt() and hc.audio.stt.transcribe_utterance")
            return self._speech
        return self._providers.get(job)

    def stt(self) -> SpeechRoute | OnDeviceSTT:
        """F095: the sealed (route, adapter) pair for speech, or the on-device marker."""
        return self._speech

    def labels(self, *, private: bool = False) -> str:
        parts = []
        for job, label in _LABELS:
            route = self._config.route(job)
            parts.append(f"{label}: local (heuristics)" if route is None else _label(label, route))
        stt = self._config.route("stt")
        if stt is not None and private and stt.leaves_mac:
            parts.append("speech: off (Private mode)")  # the route is refused; nothing is transcribed by it
        else:
            parts.append("speech: local" if stt is None else _label("speech", stt))
        return ", ".join(parts)

    def destinations(self) -> tuple[str, ...]:
        """Sorted, distinct hosts that anything (prompts, keys, speech) may be sent to: every cloud host,
        plus any custom host (local included). Bare ASCII hosts only, no scheme, port, path or key."""
        return _hosts(self._config.routes.values())

    def model_destinations(self) -> tuple[str, ...]:
        """As `destinations()`, for the planner and decisions routes only (F095 rev 2 item 1)."""
        return _hosts(route for job, route in self._config.routes.items() if job != "stt")

    def speech_destination(self, *, private: bool) -> str | None:
        """The `[stt]` host when speech would leave this Mac; None in Private mode or when it stays here."""
        route = self._config.route("stt")
        if private or route is None or not route.leaves_mac:
            return None
        return route.host


def _label(label: str, route: JobRoute) -> str:
    if route.connection is None:
        return f"{label}: local"
    where = "local" if route.local else "cloud"
    custom = ", custom host" if route.custom_host else ""
    return f"{label}: {where} ({route.provider_name}{custom})"


def _hosts(routes: Iterable[JobRoute]) -> tuple[str, ...]:
    hosts = {route.host for route in routes if route.leaves_mac}
    return tuple(sorted(host for host in hosts if host))


def _client(factory: ClientFactory | None, job: str, route: JobRoute) -> httpx.AsyncClient | None:
    client = factory(job, route) if factory is not None else None
    if client is not None:
        check_client(client)  # F090: pool-issued only, safe settings; else ValueError
    return client


def _adapter(config: AdapterConfig, clock: Clock, client: httpx.AsyncClient | None) -> Provider:
    if isinstance(config, AnthropicConfig):
        return AnthropicProvider(config, clock=clock, client=client)
    if isinstance(config, GeminiConfig):
        return GeminiProvider(config, clock=clock, client=client)
    if isinstance(config, OpenAICompatConfig):
        return OpenAICompatProvider(config, clock=clock, client=client)
    raise TypeError("unsupported adapter config")
