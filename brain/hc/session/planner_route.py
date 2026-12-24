"""The planner provider for `hc run` (F030 Rev 2 item 8): routing.toml only, never a CLI flag or env.

`load_planner()` reads the routing file once (F088) and returns the planner adapter, its model name and the
S-14 disclosure line (only when a prompt may leave this Mac). A missing or invalid file is its fixed,
scrubbed message and exit 9.

F090: the Router takes its clients from a fresh `ClientPool` (one per run), which the route carries so the
session can warm it and close it (`aclose`). When loading fails the pool is dropped unused: its clients, if
any were made, never opened a connection. Tests inject a FakeProvider through
`hc.session.run_once.RunSettings`, never through here.

F092: the route also carries the decisions job (`decisions`: a DecisionRoute, or None for heuristics only);
when its host leaves this Mac (cloud, or a custom host) the disclosure says what decision checks send.

F089: given a cache dir, the start-up reads the last `hc check` results and returns a slow-model warning for
each routed model job whose fresh (at most 1 h old) latency is over its target. Nothing is probed here: no
start-up cost and no tokens spent unasked; a stale or missing entry means no warning.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hc.core.clock import Clock
from hc.core.redact import scrub
from hc.providers import check_cache
from hc.providers.check_cache import CheckCache, key_for
from hc.providers.latency import slow_warning
from hc.providers.pool import ClientPool
from hc.providers.roles import ModelRoles
from hc.providers.routing import Router, RoutingError, load_router
from hc.session import run_text as text
from hc.session.decisions_wiring import DecisionRoute
from hc.session.observe_once import Outcome


@dataclass(frozen=True, slots=True)
class PlannerRoute:
    provider: Any = None  # a hc.providers Provider (Any: the CLI holds it and may not import providers)
    model: str = ""
    disclosure: str | None = None
    pool: Any = None  # the run's ClientPool (Any, like provider: the CLI may not import providers)
    warnings: tuple[str, ...] = ()  # F089: slow-model lines from a fresh cache entry
    custom_host: bool = False  # F116: a custom-host planner is never priced from the table
    decisions: DecisionRoute | None = None  # F092: the decisions job; None: heuristics only
    acting: str = "ax"  # vision-core: [planner] acting
    cu: Any = None  # vision-core: the computer-use provider when acting = "vision"
    asked: Any = None  # ADR 0081: the Fast-role reader of the user's words (vision routes only)
    sends: str = "ask"  # human 2026-12-25: routing.toml [planner] sends ("never_ask": no send cards)
    roles: Any = None  # ADR 0086: hc.providers.roles.ModelRoles (role -> model), None in test routes

    def __repr__(self) -> str:
        return f"PlannerRoute(model={self.model!r})"

    async def aclose(self) -> None:
        if self.pool is not None:
            await self.pool.aclose()


DEFAULT_CACHE_DIR = check_cache.DEFAULT_DIR


def load_planner(clock: Clock, *, routing_path: Path | None = None, cache_dir: Path | None = None,
                 now: Callable[[], float] = time.time,
                 private: bool = False) -> PlannerRoute | Outcome:  # fmt: skip
    """`routing_path` is for tests (the app reads the default routing.toml); no `cache_dir`, no warnings.
    `private` (F095): Private mode keeps speech on this Mac, so a cloud `[stt]` is neither labelled nor
    disclosed as a destination (forgetting it over-discloses, never under-discloses)."""
    pool = ClientPool(clock=clock)
    try:
        router = load_router(path=routing_path, clock=clock, client_factory=pool.client_factory)
        route = router.config.route("planner")
        provider = router.provider_for("planner")
        decisions = _decisions(router)
        roles = getattr(router.config, "roles", None) or ModelRoles()
    except RoutingError as err:
        return Outcome(text.EXIT_ROUTING, stderr=f"hc: {scrub(str(err))}")
    except ValueError, TypeError, OSError:
        return Outcome(text.EXIT_ROUTING, stderr="hc: the routing config couldn't be used")
    if route is None or route.model is None:
        return Outcome(text.EXIT_ROUTING, stderr="hc: the routing config needs a [planner] job")
    shown = text.disclosure(router.labels(private=private), router.model_destinations(),
                            _decisions_host(router),
                            speech_host=router.speech_destination(private=private))  # fmt: skip
    warnings = cached_warnings(router, CheckCache(cache_dir, now=now)) if cache_dir is not None else ()
    return PlannerRoute(provider=provider, model=route.model, disclosure=shown, pool=pool, warnings=warnings,
                        custom_host=route.custom_host is True, decisions=decisions,
                        acting=getattr(route, "acting", "ax"), sends=getattr(route, "sends", "ask"),
                        cu=cu_provider(route, client=_cu_client(pool, route), roles=roles), roles=roles,
                        asked=asked_reader(route, clock, client=_cu_client(pool, route),
                                           model=roles.fast))  # fmt: skip


def asked_reader(route: Any, clock: Clock, *, client: Any = None, model: str | None = None) -> Any:
    """ADR 0081 security pass: the Fast-role reader of the user's words, on the planner's Anthropic connection
    (base URL, key env from env/Keychain as today) with the fast role's model (ADR 0086; default the reader's
    own); None without a vision route."""
    if getattr(route, "acting", "ax") != "vision" or getattr(route, "adapter_config", None) is None:
        return None
    from hc.providers.anthropic import AnthropicConfig, AnthropicProvider
    from hc.session.asked_read import MODEL, AskedReader

    cfg = route.adapter_config
    try:
        provider = AnthropicProvider(AnthropicConfig(base_url=cfg.base_url, key_env=cfg.key_env,
                                                     send_key_locally=cfg.send_key_locally),
                                     clock=clock, client=client)  # fmt: skip
    except ValueError, TypeError:
        return None
    return AskedReader(provider, clock=clock, model=model or MODEL)


def _cu_client(pool: ClientPool, route: Any) -> Any:
    """vision-speed (ADR 0077): the planner's pooled client (warmed at the press), or None (a fresh client per
    call, as before) when the pool can't give one."""
    if getattr(route, "acting", "ax") != "vision":
        return None
    try:
        return pool.client_factory("planner", route)
    except ValueError, TypeError, AttributeError:
        return None


def cu_provider(route: Any, *, client: Any = None, roles: Any = None) -> Any:
    """vision-core: the computer-use adapter on the planner's connection (base URL, key env, timeouts);
    `client`: the run pool's shared keep-alive client for that connection (ADR 0077). ADR 0086: its model is
    the planner role's, and it carries the recovery role's provider (same connection) for escalation."""
    if getattr(route, "acting", "ax") != "vision" or getattr(route, "adapter_config", None) is None:
        return None
    from hc.providers.anthropic_cu import (
        DEFAULT_MODEL,
        RECOVERY_EFFORT,
        AnthropicCuConfig,
        AnthropicCuProvider,
    )

    cfg = route.adapter_config
    model = roles.planner if roles is not None else route.cu_model or DEFAULT_MODEL
    provider = AnthropicCuProvider(
        AnthropicCuConfig(base_url=cfg.base_url, key_env=cfg.key_env, model=model,
                          send_key_locally=cfg.send_key_locally),
        client=client,
    )  # fmt: skip
    if roles is not None:
        provider.recovery = provider.for_role("recovery", roles.recovery, RECOVERY_EFFORT)
        provider.escalate_after = roles.escalate_after
    return provider


def _decisions(router: Router) -> DecisionRoute | None:
    route = router.config.route("decisions")
    provider = router.provider_for("decisions")
    if route is None or route.model is None or provider is None:
        return None
    return DecisionRoute(provider=provider, model=route.model, custom_host=route.custom_host is True)


def _decisions_host(router: Router) -> str | None:
    """The decisions job's host when prompts to it may leave this Mac (as Router.destinations() decides)."""
    route = router.config.route("decisions")
    if route is None or (route.local and not route.custom_host):
        return None
    return route.host


def cached_warnings(router: Router, cache: CheckCache) -> tuple[str, ...]:
    """A warning per routed model job whose fresh cached latency is over its target (F089)."""
    out = []
    for job in ("planner", "decisions"):
        route = router.config.route(job)
        key = key_for(route) if route is not None else None
        result = cache.latency(key) if key is not None else None
        if route is not None and route.model is not None and result is not None:
            line = slow_warning(job, route.provider_name, route.model, result)
            if line is not None:
                out.append(line)
    return tuple(out)
