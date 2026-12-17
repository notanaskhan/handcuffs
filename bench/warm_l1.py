"""L1 micro-bench (F090 rev 2 item 9): ttft of one planner turn, cold vs warm, over the in-process HTTP/1.1
server on a Unix socket (tests/unit/providers/uds_server.py). No network, no key, no real model.

- cold: a fresh ClientPool per round, so the turn opens its own connection;
- warm: a fresh ClientPool per round, `warm("planner")` awaited first, so the turn reuses that connection.
ttft = from asking for the stream to its first chunk. The server adds CONNECT_COST_S on each new
connection, a stand-in for the TCP + TLS handshake a Unix socket doesn't have (stated in the result).

Recorded, never asserted: the harness and its thresholds are F099/F100. `make bench` writes
bench/results/warm.json.
"""

import asyncio
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "brain", ROOT / "tests"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from hc.core.clock import SystemClock  # noqa: E402
from hc.core.ids import AgentId  # noqa: E402
from hc.providers.pool import ClientPool  # noqa: E402
from unit.providers.compat_helpers import request  # noqa: E402
from unit.providers.pool_helpers import router, sse_reply  # noqa: E402
from unit.providers.uds_server import Reply, Seen, UDSServer  # noqa: E402

OUT = ROOT / "bench" / "results" / "warm.json"
CONNECT_COST_S = 0.03
AGENT = AgentId("agt_bench")


class _Server(UDSServer):
    """The test server, plus a fixed delay on the first request of each new connection."""

    def __init__(self, path: Path) -> None:
        super().__init__(path, self._respond)
        self._served: set[int] = set()

    def _respond(self, seen: Seen) -> Reply:
        reply = sse_reply(seen)
        if seen.conn not in self._served:
            self._served.add(seen.conn)
            reply.delay_s = CONNECT_COST_S
        return reply


async def _ttft_ms(provider: Any) -> float:
    start = time.perf_counter()
    stream = provider.stream(request())
    try:
        await anext(stream)
        return (time.perf_counter() - start) * 1000
    finally:
        await stream.aclose()


def _stats(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]
    return {"p50": float(statistics.median(ordered)), "p95": float(p95), "min": float(ordered[0]),
            "max": float(ordered[-1])}  # fmt: skip


async def _profile(directory: Path, rounds: int, warm: bool) -> tuple[list[float], int]:
    async with _Server(directory / ("w" if warm else "c")) as server:
        times = []
        for _ in range(rounds):
            pool = ClientPool(clock=SystemClock(), _uds=str(server.path))
            provider = router(pool).provider_for("planner")
            if warm:
                task = pool.warm("planner", agent=AGENT)
                assert task is not None
                await task
            times.append(await _ttft_ms(provider))
            await pool.aclose()
        return times, server.accepts


async def measure(directory: Path, rounds: int = 20) -> dict[str, Any]:
    cold, cold_accepts = await _profile(directory, rounds, warm=False)
    warm, warm_accepts = await _profile(directory, rounds, warm=True)
    return {
        "bench": "L1 warm vs cold ttft", "transport": "uds", "rounds": rounds,
        "connect_cost_ms": CONNECT_COST_S * 1000,
        "cold_ttft_ms": _stats(cold), "warm_ttft_ms": _stats(warm),
        "cold_accepts": cold_accepts, "warm_accepts": warm_accepts,
        "note": "recorded, not asserted: thresholds arrive with the harness (F099/F100); a Unix socket has "
                "no TCP/TLS handshake, so connect_cost_ms stands in for it",
    }  # fmt: skip


def write(result: dict[str, Any], path: Path = OUT) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="hcb") as tmp:
        result = asyncio.run(measure(Path(tmp)))
    write(result)
    cold, warm = result["cold_ttft_ms"]["p50"], result["warm_ttft_ms"]["p50"]
    print(f"warm bench: ttft p50 cold {cold:.1f} ms, warm {warm:.1f} ms -> {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
