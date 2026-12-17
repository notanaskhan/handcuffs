"""F139 rows ttft_{cold,warm}_{fake,wall}: time to first token through the real ClientPool, Router and
openai-compat adapter (pool-issued clients), over ClockedServer. Closes F090's "ttft reduction" bench step.

Per round a fresh pool. Cold: the turn opens its own connection. Warm: `pool.warm("planner")` is awaited
first, so the turn reuses it. TTFT = from `stream()` to its first chunk. Text-only requests, never images.
"""

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hc.core.clock import FakeClock, SystemClock
from hc.core.ids import AgentId
from hc.providers.pool import ClientPool
from launchbench import stats
from launchbench.clocked_server import ClockedServer
from launchbench.profile import Profile
from launchbench.rows import NOTES
from unit.providers.compat_helpers import request
from unit.providers.pool_helpers import router

AGENT = AgentId("agt_bench")


@dataclass
class Sampled:
    times_ms: list[float]
    accepts: int
    turn_new_connections: int


async def _first_chunk(provider: Any) -> None:
    stream = provider.stream(request())
    try:
        await anext(stream)
    finally:
        await stream.aclose()


async def sample(path: Path, profile: Profile, rounds: int, *, warm: bool, fake: bool,
                 close_after_reply: bool = False) -> Sampled:  # fmt: skip
    """`rounds` turns on one server. fake: TTFT on the server-driven FakeClock (nothing slept); wall:
    perf_counter with connect_ms really slept."""
    clock = FakeClock()
    times: list[float] = []
    new = 0
    async with ClockedServer(path, profile, clock, sleep_connect=not fake,
                             close_after_reply=close_after_reply) as server:  # fmt: skip
        for _ in range(rounds):
            pool = ClientPool(clock=SystemClock(), _uds=str(server.path))
            try:
                provider = router(pool).provider_for("planner")
                if warm:
                    task = pool.warm("planner", agent=AGENT)
                    if task is None:
                        raise RuntimeError("the planner route has no pooled client")
                    await task
                accepts, fake_start, wall_start = server.accepts, clock.monotonic_ns(), time.perf_counter_ns()
                await _first_chunk(provider)
                wall_end = time.perf_counter_ns()
                new += server.accepts - accepts
                times.append(((clock.monotonic_ns() - fake_start) if fake else (wall_end - wall_start)) / 1e6)
            finally:
                await pool.aclose()
        return Sampled(times, server.accepts, new)


def _row(runs: list[Sampled], rounds: int, note: str) -> dict[str, Any]:
    best, p50s = stats.best_of([run.times_ms for run in runs])
    chosen = runs[[run.times_ms for run in runs].index(best)]
    spread = stats.spread_note(p50s) if len(runs) > 1 else None
    note += f"; {spread}" if spread else ""
    return {"status": "ok", **stats.summary(best), "run_p50s": p50s, "note": note,
            "counts": {"rounds": rounds, "accepts": chosen.accepts,
                       "turn_new_connections": chosen.turn_new_connections}}  # fmt: skip


async def measure(directory: Path, profile: Profile, *, rounds: int, runs: int,
                  close_after_reply: bool = False) -> dict[str, dict[str, Any]]:  # fmt: skip
    out: dict[str, dict[str, Any]] = {}
    for warm in (False, True):
        kind = "warm" if warm else "cold"
        fake = await sample(directory / f"f{kind[0]}", profile, rounds, warm=warm, fake=True,
                            close_after_reply=close_after_reply)  # fmt: skip
        out[f"ttft_{kind}_fake"] = _row([fake], rounds, NOTES["ttft_fake"])
        wall = [await sample(directory / f"w{kind[0]}{i}", profile, rounds, warm=warm, fake=False,
                             close_after_reply=close_after_reply) for i in range(runs)]  # fmt: skip
        out[f"ttft_{kind}_wall"] = _row(wall, rounds, NOTES["ttft_wall"])
    return out
