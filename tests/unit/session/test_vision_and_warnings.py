"""F089 in `hc run`: the slow-model warning at start comes only from a fresh cache entry (no probe, no
start-up cost), and a refused vision job maps to exit 16 with its fixed line."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.providers import capabilities, probe
from hc.providers.check_cache import LATENCY_TTL_S, CheckCache, key_for
from hc.providers.probe import ProbeResult
from hc.providers.routing import load_routing
from hc.session import run_text
from hc.session.planner_route import PlannerRoute, load_planner
from unit.providers.routing_helpers import write
from unit.session.run_support import turn

NOW = 1_800_000_000.0
ROUTING = '[planner]\nprovider = "ollama"\nmodel = "llama3.2:3b"\n'
WARNING = (
    "hc: slow model: planner (ollama llama3.2:3b) took 5.0 s to the first token and 5.2 s in total on its "
    "last check; each step will take at least 5.2 s, over the 3.5 s target."
)


@pytest.fixture
def no_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    async def refuse(*_: Any, **__: Any) -> Any:
        raise AssertionError("hc run must never probe at start")

    monkeypatch.setattr(probe, "probe_latency", refuse)


def planner(tmp: Path, now: float, saved: ProbeResult | None) -> PlannerRoute:
    (tmp / "cfg").mkdir(mode=0o700, parents=True, exist_ok=True)
    path = write(tmp / "cfg", ROUTING)
    if saved is not None:
        key = key_for(load_routing(path).route("planner"))  # type: ignore[arg-type]
        assert key is not None
        assert CheckCache(tmp / "handcuffs", now=lambda: NOW).save(latencies={key: saved})
    got = load_planner(FakeClock(), routing_path=path, cache_dir=tmp / "handcuffs", now=lambda: now)
    assert isinstance(got, PlannerRoute)
    asyncio.run(got.aclose())
    return got


def test_fresh_slow_entry_warns(tmp_path: Path, no_probe: None) -> None:
    assert planner(tmp_path, NOW + 60, ProbeResult("ok", 5000.0, 5200.0)).warnings == (WARNING,)


def test_stale_or_missing_entry_no_warning(tmp_path: Path, no_probe: None) -> None:
    assert planner(tmp_path, NOW + LATENCY_TTL_S + 60, ProbeResult("ok", 5000.0, 5200.0)).warnings == ()
    assert planner(tmp_path / "other", NOW, None).warnings == ()


def test_fast_entry_no_warning(tmp_path: Path, no_probe: None) -> None:
    assert planner(tmp_path, NOW, ProbeResult("ok", 300.0, 400.0)).warnings == ()


def test_no_cache_dir_reads_nothing(tmp_path: Path) -> None:
    (tmp_path / "cfg").mkdir(mode=0o700)
    got = load_planner(FakeClock(), routing_path=write(tmp_path / "cfg", ROUTING))
    assert isinstance(got, PlannerRoute) and got.warnings == ()
    asyncio.run(got.aclose())


def test_exit_code_and_mapping() -> None:
    assert run_text.EXIT_VISION == 16
    err = capabilities.VisionRefused(job="planner", provider="ollama", model="llama3.2:3b", source="config")
    outcome = run_text.vision_refused(err)
    assert outcome.code == 16
    assert outcome.stderr == (
        "hc: vision refused: the planner model (ollama llama3.2:3b) is text-only "
        "(routing.toml vision = false)."
    )


def test_run_turn_maps_a_vision_refusal_to_exit_16(monkeypatch: pytest.MonkeyPatch) -> None:
    import hc.session.turn_feed as turn_feed  # F066: the turn's reader calls stream_turn

    def refuse(*_: Any, **__: Any) -> Any:
        raise capabilities.VisionRefused(job=None, provider="fake", model="fake-model", source="unknown")

    monkeypatch.setattr(turn_feed, "stream_turn", refuse)
    result = asyncio.run(turn([]))
    assert result.code == 16
    assert result.err[-1].startswith("hc: vision refused: ")
    assert result.session.claims.holder("com.apple.Notes") is None  # released
    assert result.link.types().count("act") == 0
