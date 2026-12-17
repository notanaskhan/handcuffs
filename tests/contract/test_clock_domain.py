"""F049 Rev 2 V4 (evaluator MEDIUM 4): brain and client read one clock domain for `ts_ns` and `expires_ns`.

`hc-clock-check` (a tiny Swift product built by `make test-brain`) prints
`DispatchTime.now().uptimeNanoseconds`; the value must lie between two `time.monotonic_ns()` reads taken
around the spawn. A ticket minted with Python's clock is then judged by the client on the same clock.
Offline: it only runs a local binary that reads a clock.
"""

import subprocess
import time
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[2] / "app/.build/debug/hc-clock-check"


@pytest.mark.timing  # reads the real monotonic clock around a process spawn (serial pass, ADR 0029)
def test_the_client_uptime_lies_inside_the_brain_monotonic_bracket() -> None:
    if not BIN.exists():
        pytest.fail(
            f"{BIN} is missing: `make test-brain` builds it (cd app && swift build --product hc-clock-check)"
        )
    before = time.monotonic_ns()
    out = subprocess.run([str(BIN)], capture_output=True, text=True, timeout=30, check=True).stdout
    after = time.monotonic_ns()
    client = int(out.strip())
    assert before <= client <= after
