"""F089 e2e_fake: `hc run` prints the slow-model warning at start from a fresh cache entry only, and never
probes (no start-up cost, no tokens spent unasked). Offline: the routed planner's host is unreachable here,
so the turn itself fails with exit 11, as in the F090 warm test."""

from pathlib import Path
from typing import Any

import pytest

from e2e.test_run_cli import client_bin, run
from hc.cli import run_cmd, task_body
from hc.providers import probe
from hc.providers.check_cache import LATENCY_TTL_S, CheckCache, key_for
from hc.providers.probe import ProbeResult
from hc.providers.routing import Router
from hc.providers.routing_config import parse_routing
from hc.session import planner_route

__all__ = ["client_bin"]

NOW = 1_800_000_000.0
PLANNER = {"provider": "ollama", "model": "fake-chat-model", "base_url": "http://localhost:11434/v1"}
WARNING = "hc: slow model: planner (ollama fake-chat-model) took 5.0 s to the first token"


async def run_with_cache(short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch,
                         now: float) -> Any:  # fmt: skip
    config = parse_routing({"planner": PLANNER})
    key = key_for(config.route("planner"))  # type: ignore[arg-type]
    assert key is not None
    CheckCache(tmp_path / "cache", now=lambda: NOW).save(latencies={key: ProbeResult("ok", 5000.0, 5200.0)})

    def offline_router(**kw: Any) -> Router:
        return Router(config, clock=kw["clock"], client_factory=kw["client_factory"])

    async def never(*_: Any, **__: Any) -> Any:
        raise AssertionError("hc run must never probe")

    real = planner_route.load_planner
    monkeypatch.setattr(planner_route, "load_router", offline_router)
    monkeypatch.setattr(probe, "probe_latency", never)
    monkeypatch.setattr(task_body, "load_planner",  # F101: the route moved to task_body
                        lambda clock, **kw: real(clock, cache_dir=tmp_path / "cache",
                                                 now=lambda: now))  # fmt: skip
    return await run(short_tmp, tmp_path, client_bin, None, monkeypatch=monkeypatch)


@pytest.mark.asyncio
async def test_fresh_slow_entry_warns_at_start(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    result = await run_with_cache(short_tmp, tmp_path, client_bin, monkeypatch, NOW + 60)
    assert result.code == 11, result.err
    assert WARNING in result.err


@pytest.mark.asyncio
async def test_stale_entry_no_warning(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                      monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    result = await run_with_cache(short_tmp, tmp_path, client_bin, monkeypatch, NOW + LATENCY_TTL_S + 60)
    assert "slow model" not in result.err


def test_run_main_reads_the_user_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def fake_run_task(args: Any, cfg: Any) -> int:
        seen["cache_dir"] = cfg.cache_dir
        return 0

    monkeypatch.setattr(run_cmd, "run_task", fake_run_task)
    assert run_cmd.run_main(["task", "--app", "Notes"]) == 0
    assert seen["cache_dir"] == planner_route.DEFAULT_CACHE_DIR
