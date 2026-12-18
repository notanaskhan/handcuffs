"""F053 test step 4 (contract Rev 1 § 1.5, Rev 3 § 3.5, mutant M11): the benchmark counter of bring-forwards.

`FocusCount.add` counts a bring step only when the client made an activation (`return_us` not null: 0 means
"activated, not yet restored" with a hold). Per (agent, app); never anything else.
"""

import pytest

from hc.core.ids import AgentId
from hc.telemetry.focus_count import FocusCount

CLI = AgentId("agt_cli")
OTHER = AgentId("agt_bo")


def test_starts_at_zero() -> None:
    assert FocusCount().total() == 0 and FocusCount().get(CLI, "com.apple.Notes") == 0


@pytest.mark.parametrize("return_us", [0, 41_000])
def test_an_activation_counts_once(return_us: int) -> None:
    count = FocusCount()
    assert count.add(CLI, "com.apple.Notes", return_us=return_us) is True
    assert count.get(CLI, "com.apple.Notes") == 1 and count.total() == 1


def test_no_activation_no_count() -> None:
    count = FocusCount()
    assert count.add(CLI, "com.apple.Notes", return_us=None) is False
    assert count.total() == 0


def test_per_agent_and_app() -> None:
    count = FocusCount()
    count.add(CLI, "com.apple.Notes", return_us=0)
    count.add(CLI, "com.apple.Notes", return_us=0)
    count.add(CLI, "com.apple.TextEdit", return_us=0)
    count.add(OTHER, "com.apple.Notes", return_us=0)
    assert count.get(CLI, "com.apple.Notes") == 2 and count.get(CLI, "com.apple.TextEdit") == 1
    assert count.get(OTHER, "com.apple.Notes") == 1 and count.total() == 4
    assert count.per_app(CLI) == {"com.apple.Notes": 2, "com.apple.TextEdit": 1}


@pytest.mark.parametrize("bad", [-1, 1.5, True, "0"])
def test_a_bad_return_us_is_refused(bad: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        FocusCount().add(CLI, "com.apple.Notes", return_us=bad)  # type: ignore[arg-type]
