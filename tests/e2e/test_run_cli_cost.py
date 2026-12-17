"""F116: `hc run` end to end writes one `cost` span per turn and prints the labelled estimate line (offline)."""

from pathlib import Path

import pytest

from e2e.test_run_cli import THREE, WHO, client_bin, run, spans  # noqa: F401  (client_bin is a fixture)
from hc.providers.fake import FakeProvider

CANARY = "CANARY-f116-cost"


@pytest.mark.asyncio
async def test_one_cost_span_per_turn_and_a_labelled_line(short_tmp: Path, tmp_path: Path,
                                                           client_bin: Path) -> None:  # noqa: F811  # fmt: skip
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE), task=f"Add bread {CANARY}")
    assert result.code == 0, result.err
    costs = [s for s in spans(tmp_path) if s["span"] == "cost"]
    assert len(costs) == 1
    (span,) = costs
    assert (span["agent"], span["app"], span["ms"]) == ("agt_cli", "com.apple.Notes", 0)
    assert span["turn"] and span["approx"] is True and span["in_tokens"] > 0
    assert "cost_musd" not in span  # the fake provider has no price: never a $0 stand-in
    (line,) = [line for line in result.out.splitlines() if "cost estimate" in line]
    assert line.startswith(f"{WHO} cost estimate (session): unknown")
    assert CANARY not in line and CANARY not in str(spans(tmp_path))
