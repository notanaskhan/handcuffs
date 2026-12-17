"""Image support per configured model (F089, docs/sprints/F089.md section 1 and rev 2 items 10, 12, 13).

The verdict for a job, in order: routing.toml's `vision = true | false` (`false` always wins); a fresh
cached provider verdict for that exact provider, model and base URL; the provider's own metadata
(`metadata.lookup`, only to the job's own host through its pool-issued client, at most LOOKUP_TIMEOUT_S);
otherwise unknown, which counts as not supported. Concurrent callers share one in-flight lookup per job.
A definite provider verdict is written to the cache (unless `remember=False`, as `hc check` writes once at
the end); unknown and config verdicts never are.

`ensure_vision(job)` is the pre-flight check: callers run it before capturing a frame, so a screenshot is
never even taken for a model that can't use it (S-14), and pass the verdict to `stream_turn`.
"""

import asyncio
from collections.abc import Awaitable, Callable

import httpx

from hc.providers import metadata
from hc.providers.check_cache import CheckCache, key_for
from hc.providers.routing_config import JobRoute, RoutingConfig
from hc.providers.vision import ImageSupport, VisionRefused, _make

__all__ = ["Capabilities", "ClientSource", "ImageSupport", "VisionRefused", "configured"]

type ClientSource = Callable[[str, JobRoute], httpx.AsyncClient | None]
type Lookup = Callable[[JobRoute, httpx.AsyncClient], Awaitable[bool | None]]


def configured(job: str, route: JobRoute) -> ImageSupport | None:
    """routing.toml's override for the job, if it sets one."""
    key = key_for(route)
    if route.vision is None or key is None:
        return None
    return _make(job, key.provider, key.model, key.url, route.vision, "config")


class Capabilities:
    def __init__(self, config: RoutingConfig, *, clients: ClientSource | None, cache: CheckCache | None,
                 lookup: Lookup | None = None) -> None:  # fmt: skip
        self._config = config
        self._clients = clients
        self._cache = cache
        self._lookup = lookup
        self._inflight: dict[str, asyncio.Task[bool | None]] = {}

    def __repr__(self) -> str:
        return "Capabilities()"

    async def image_support(self, job: str, *, fresh: bool = False, remember: bool = True) -> ImageSupport:
        """The job's verdict. `fresh` skips the cache (hc check); `remember=False` leaves the cache alone."""
        route = self._route(job)
        key = key_for(route)
        if key is None:
            raise ValueError("vision needs a routed model job: planner or decisions")
        override = configured(job, route)
        if override is not None:
            return override
        if not fresh and self._cache is not None:
            cached = self._cache.image(key)
            if cached is not None:
                return _make(job, key.provider, key.model, key.url, cached, "provider")
        said = await self._shared(job, route)
        if said is None:
            return _make(job, key.provider, key.model, key.url, False, "unknown")
        if remember and self._cache is not None:
            self._cache.save(images={key: said})
        return _make(job, key.provider, key.model, key.url, said, "provider")

    async def ensure_vision(self, job: str) -> ImageSupport:
        support = await self.image_support(job)
        if not support.supported:
            raise VisionRefused(
                job=job, provider=support.provider, model=support.model, source=support.source
            )
        return support

    def _route(self, job: str) -> JobRoute:
        route = self._config.route(job)
        if job not in ("planner", "decisions") or route is None or route.model is None:
            raise ValueError("vision needs a routed model job: planner or decisions")
        return route

    async def _shared(self, job: str, route: JobRoute) -> bool | None:
        task = self._inflight.get(job)
        if task is None:
            task = asyncio.ensure_future(self._ask(job, route))
            self._inflight[job] = task
            task.add_done_callback(lambda _: self._inflight.pop(job, None))
        return await asyncio.shield(task)

    async def _ask(self, job: str, route: JobRoute) -> bool | None:
        """Only the job's pool-issued client; no client means unknown (never an ad-hoc client)."""
        if self._clients is None:
            return None
        client: httpx.AsyncClient | None = None
        try:
            client = self._clients(job, route)
        except Exception:  # a closed pool, a refused client: unknown
            client = None
        if client is None:
            return None
        lookup = self._lookup or metadata.lookup
        return await lookup(route, client)
