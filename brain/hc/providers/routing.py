"""Per-job model routing (F088, docs/sprints/F088.md rev 2).

`load_routing()` reads `~/Library/Application Support/handcuffs/routing.toml` once (`routing_file`) and
validates it strictly (`routing_config`): every problem is a `RoutingError` at start-up, never mid-task.
`Router` then builds and caches one adapter per model job, so after a successful load `provider_for`
can't raise a config error and F090 can keep each job's connection warm.

`labels()` is the human-readable summary ("planner: cloud (anthropic), decisions: local (ollama),
speech: local") and `destinations()` the cloud hosts for the start-up disclosure line (US-15). Neither
ever holds a URL, path, port, key or key env name: only job names, provider names and bare hosts. A host
other than the provider's usual one is labelled "custom host" and always listed as a destination.
"""

from collections.abc import Callable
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

__all__ = ["DEFAULT_PATH", "JOBS", "ClientFactory", "FileAccess", "JobRoute", "OnDeviceSTT", "Router",
           "RoutingConfig", "RoutingError", "StatLike", "load_router", "load_routing"]  # fmt: skip

type ClientFactory = Callable[[str, JobRoute], httpx.AsyncClient | None]
_LABELS = (("planner", "planner"), ("decisions", "decisions"), ("stt", "speech"))


def load_routing(path: Path | None = None, *, access: FileAccess | None = None) -> RoutingConfig:
    """The validated config. `path` and `access` are for tests; the app always uses DEFAULT_PATH."""
    return parse_routing(read_config(DEFAULT_PATH if path is None else path, access or FileAccess()))


def load_router(path: Path | None = None, *, clock: Clock, client_factory: ClientFactory | None = None,
                access: FileAccess | None = None) -> Router:  # fmt: skip
    return Router(load_routing(path, access=access), clock=clock, client_factory=client_factory)


class Router:
    """One adapter per model job, built here from the validated config and reused for every call.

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
        for job in ("planner", "decisions"):
            route = config.route(job)
            if route is not None and route.adapter_config is not None:
                client = client_factory(job, route) if client_factory is not None else None
                if client is not None:
                    check_client(client)  # F090: pool-issued only, safe settings; else ValueError
                self._providers[job] = _adapter(route.adapter_config, clock, client)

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
        """The cached adapter; `None` for absent decisions (heuristics only); a marker for speech."""
        if job not in JOBS:
            raise ValueError("unknown job (known: planner, decisions, stt)")
        if job == "stt":
            return OnDeviceSTT()
        return self._providers.get(job)

    def labels(self) -> str:
        parts = []
        for job, label in _LABELS:
            route = self._config.route(job)
            if route is None:
                parts.append(f"{label}: local (heuristics)")
            elif route.adapter_config is None:
                parts.append(f"{label}: local")
            else:
                where = "local" if route.local else "cloud"
                custom = ", custom host" if route.custom_host else ""
                parts.append(f"{label}: {where} ({route.provider_name}{custom})")
        return ", ".join(parts)

    def destinations(self) -> tuple[str, ...]:
        """Sorted, distinct hosts that prompts (and keys) may be sent to: every cloud host, plus any custom
        host (local included). Bare ASCII hosts only (punycode for IDN), no scheme, port, path or key."""
        routes = self._config.routes.values()
        hosts = {route.host for route in routes if not route.local or route.custom_host}
        return tuple(sorted(host for host in hosts if host))


def _adapter(config: AdapterConfig, clock: Clock, client: httpx.AsyncClient | None) -> Provider:
    if isinstance(config, AnthropicConfig):
        return AnthropicProvider(config, clock=clock, client=client)
    if isinstance(config, GeminiConfig):
        return GeminiProvider(config, clock=clock, client=client)
    if isinstance(config, OpenAICompatConfig):
        return OpenAICompatProvider(config, clock=clock, client=client)
    raise TypeError("unsupported adapter config")
