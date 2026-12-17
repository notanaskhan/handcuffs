"""`hc check` (F089, docs/sprints/F089.md section 4): image support and latency for each routed model job.

1. Load routing.toml once (a problem is its fixed message, exit 9), with a fresh ClientPool.
2. Say what is sent where before any request: a short fixed latency check and a model-info request, to
   each cloud or custom host; never a task, screen text or a screenshot.
3. For each routed model job: the image verdict (routing.toml, else the provider's metadata looked up
   fresh through the job's pool client, else unknown), then warm the job's connection (F090) so the number
   matches a real turn, then one probe (`probe_latency`, fixed request, no content).
4. Print one line per job, the speech route (F095: never probed), then any slow-model warnings.
5. Only then write the cache, once, atomically: a Ctrl-C before the end writes nothing.
The pool and the timing log close on every exit. Tests inject FakeProviders (`providers`) and a
MockTransport client source (`clients`) through CheckConfig only, never through a flag or env.
"""

import asyncio
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hc.core.clock import Clock
from hc.core.ids import AgentId
from hc.core.printable import safe_text
from hc.core.spans import SpanRecorder
from hc.providers import check_cache
from hc.providers.capabilities import Capabilities, ImageSupport
from hc.providers.check_cache import CheckCache, RouteKey, key_for
from hc.providers.pool import ClientPool
from hc.providers.probe import ProbeResult, probe_latency, slow_warning
from hc.providers.routing import Router, RoutingError, load_router
from hc.session import run_text as text
from hc.session.session import RUN_AGENT
from hc.telemetry.timing import TimingLog

__all__ = ["CheckConfig", "check_models"]

MODEL_JOBS = ("planner", "decisions")
DISCLOSURE = ("hc check sends a short fixed latency check and a model-info request to {hosts}: no task, "
              "screen text or screenshots.")  # fmt: skip
_IMAGES = {("config", True): "yes (routing.toml)", ("config", False): "no (routing.toml)",
           ("provider", True): "yes (provider metadata)",
           ("provider", False): "no (provider metadata)"}  # fmt: skip


@dataclass(kw_only=True)
class CheckConfig:
    clock: Clock
    out: Callable[[str], None]
    err: Callable[[str], None]
    now: Callable[[], float] = time.time
    cache_dir: Path | None = check_cache.DEFAULT_DIR
    timing_dir: Path | None = None
    routing_path: Path | None = None  # tests only: the app reads the default routing.toml
    providers: Mapping[str, Any] | None = None  # tests only: a FakeProvider per job
    clients: Any = None  # tests only: a ClientSource for metadata lookups; default: the run's pool


async def check_models(cfg: CheckConfig) -> int:
    pool = ClientPool(clock=cfg.clock)
    timing = TimingLog(cfg.timing_dir, cfg.clock) if cfg.timing_dir is not None else None
    try:
        router = _load(cfg, pool)
        if isinstance(router, str):
            cfg.err(router)
            return text.EXIT_ROUTING
        return await _check(cfg, router, pool, timing)
    finally:
        await pool.aclose()
        if timing is not None:
            timing.close()


def _load(cfg: CheckConfig, pool: ClientPool) -> Router | str:
    try:
        return load_router(path=cfg.routing_path, clock=cfg.clock, client_factory=pool.client_factory)
    except RoutingError as err:
        return f"hc: {safe_text(str(err), 300)}"
    except ValueError, TypeError, OSError:
        return "hc: the routing config couldn't be used"


async def _check(cfg: CheckConfig, router: Router, pool: ClientPool, timing: SpanRecorder | None) -> int:
    hosts = router.model_destinations()  # F095: never the [stt] host; nothing is sent there
    if hosts:
        cfg.out(DISCLOSURE.format(hosts=", ".join(safe_text(h, 255) for h in hosts)))
    cache = CheckCache(cfg.cache_dir, now=cfg.now) if cfg.cache_dir is not None else None
    caps = Capabilities(router.config, clients=cfg.clients or pool.client_factory, cache=cache)
    agent = RUN_AGENT.id
    images: dict[RouteKey, bool] = {}
    latencies: dict[RouteKey, ProbeResult] = {}
    warnings: list[str] = []
    for job in MODEL_JOBS:
        route = router.config.route(job)
        if route is None or route.model is None:
            cfg.out(f"{job}: heuristics only (no model)")
            continue
        verdict = await caps.image_support(job, fresh=True, remember=False)
        provider = cfg.providers[job] if cfg.providers is not None else router.provider_for(job)  # type: ignore[call-overload]
        if cfg.providers is None:
            await _warm(pool, job, agent, timing)
        result = await probe_latency(provider, route.model, agent=agent, clock=cfg.clock, timing=timing)
        cfg.out(_line(job, route.provider_name, route.model, verdict, result))
        warning = slow_warning(job, route.provider_name, route.model, result)
        if warning is not None:
            warnings.append(warning)
        key = key_for(route)
        if key is not None:
            latencies[key] = result
            if verdict.source == "provider":
                images[key] = verdict.supported
    cfg.out(_speech(router))
    for warning in warnings:
        cfg.out(warning)
    if cache is not None:
        cache.save(images=images, latencies=latencies)
    return text.EXIT_OK


async def _warm(pool: ClientPool, job: str, agent: AgentId, timing: SpanRecorder | None) -> None:
    """Warm the job's pooled connection and wait for it (it never fails or raises)."""
    task = pool.warm(job, agent=agent, timing=timing)
    if task is not None:
        await asyncio.wait({task})


def _speech(router: Router) -> str:
    """F095: the `[stt]` route, never probed (there is no audio to send, and a probe would cost money)."""
    route = router.config.route("stt")
    if route is None or route.model is None:
        return "speech: on device"
    where = "cloud" if not route.local else "local"
    custom = ", custom host" if route.custom_host else ""
    name = f"{safe_text(route.provider_name, 40)} {safe_text(route.model, 100)}"
    return f"speech: {name} ({where}{custom}) | not probed"


def _line(job: str, provider: str, model: str, verdict: ImageSupport, result: ProbeResult) -> str:
    images = _IMAGES.get((verdict.source, verdict.supported), "unknown, counts as no")
    return f"{job}: {safe_text(provider, 40)} {safe_text(model, 100)} | images: {images} | {_latency(result)}"


def _latency(result: ProbeResult) -> str:
    total = result.total_ms / 1000
    if result.outcome == "timeout":
        return "latency check timed out"
    if result.outcome == "error":
        return "latency check failed"
    if result.ttft_ms is None:
        return f"no text, total {total:.1f} s"
    return f"first token {result.ttft_ms / 1000:.1f} s, total {total:.1f} s"
