"""The planner provider for `hc run` (F030 Rev 2 item 8): routing.toml only, never a CLI flag or env.

`load_planner()` reads the routing file once (F088) and returns the planner adapter, its model name and the
S-14 disclosure line (only when a prompt may leave this Mac). A missing or invalid file is its fixed,
scrubbed message and exit 9. Tests inject a FakeProvider through `hc.session.run_once.RunSettings`, never
through here.
"""

from dataclasses import dataclass
from typing import Any

from hc.core.clock import Clock
from hc.core.redact import scrub
from hc.providers.routing import RoutingError, load_router
from hc.session import run_text as text
from hc.session.observe_once import Outcome


@dataclass(frozen=True, slots=True)
class PlannerRoute:
    provider: Any = None  # a hc.providers Provider (Any: the CLI holds it and may not import providers)
    model: str = ""
    disclosure: str | None = None

    def __repr__(self) -> str:
        return f"PlannerRoute(model={self.model!r})"


def load_planner(clock: Clock) -> PlannerRoute | Outcome:
    try:
        router = load_router(clock=clock)
        route = router.config.route("planner")
        provider = router.provider_for("planner")
    except RoutingError as err:
        return Outcome(text.EXIT_ROUTING, stderr=f"hc: {scrub(str(err))}")
    except ValueError, TypeError, OSError:
        return Outcome(text.EXIT_ROUTING, stderr="hc: the routing config couldn't be used")
    if route is None or route.model is None:
        return Outcome(text.EXIT_ROUTING, stderr="hc: the routing config needs a [planner] job")
    hosts = router.destinations()
    shown = text.disclosure(router.labels(), hosts) if hosts else None
    return PlannerRoute(provider=provider, model=route.model, disclosure=shown)
