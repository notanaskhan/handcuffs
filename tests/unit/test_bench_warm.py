"""F090 rev 2 item 9: the L1 micro-bench (`make bench`) measures ttft warm vs cold over the in-process
Unix-socket server and writes `bench/results/warm.json`. Recorded, never asserted (the harness is F099)."""

import asyncio
import importlib.util
import json
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).parents[2]


def bench() -> ModuleType:
    spec = importlib.util.spec_from_file_location("warm_l1", ROOT / "bench/warm_l1.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bench_records_warm_and_cold_ttft(short_tmp: Path, tmp_path: Path) -> None:
    warm_l1 = bench()
    result = asyncio.run(warm_l1.measure(short_tmp, rounds=3))
    assert result["rounds"] == 3 and result["transport"] == "uds"
    for profile in ("cold", "warm"):
        stats = result[f"{profile}_ttft_ms"]
        assert set(stats) == {"p50", "p95", "min", "max"}
        assert all(isinstance(v, float) and v >= 0 for v in stats.values())
    assert result["cold_accepts"] == 3 and result["warm_accepts"] == 3  # one connection per round
    assert "not asserted" in result["note"]
    out = tmp_path / "results" / "warm.json"
    warm_l1.write(result, out)
    assert json.loads(out.read_text()) == result


def test_make_bench_runs_the_warm_bench() -> None:
    makefile = (ROOT / "Makefile").read_text()
    assert "bench/warm_l1.py" in makefile
