"""F005: app claims registry (docs/sprints/F005.md)."""

import threading
from typing import Any

import pytest

from hc.core.claims import ClaimConflict, ClaimError, ClaimRegistry
from hc.core.ids import AgentId
from hc.core.refs import AgentRef, AppRef

A = AgentRef(id=AgentId("agt_a"), name="Nova")
B = AgentRef(id=AgentId("agt_b"), name="Kit")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=10, name="Notes")
OTHER_NOTES = AppRef(bundle_id="com.example.Notes", pid=11, name="Notes")
SAFARI = AppRef(bundle_id="com.apple.Safari", pid=12, name="Safari")


def test_claim_conflict_release_and_reclaim() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    with pytest.raises(ClaimConflict) as info:
        reg.claim(B, NOTES)
    assert info.value.holder.id == A.id
    assert info.value.bundle_id == "com.apple.Notes"
    for part in ("Nova", "agt_a", "com.apple.Notes"):
        assert part in str(info.value)
    reg.release(A, "com.apple.Notes")
    reg.claim(B, NOTES)
    assert reg.holder("com.apple.Notes") == B


def test_release_all_empties_and_reports() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    reg.claim(B, SAFARI)
    assert sorted(reg.release_all()) == ["com.apple.Notes", "com.apple.Safari"]
    assert reg.claims() == {}


def test_keyed_by_bundle_id_not_display_name() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    reg.claim(B, OTHER_NOTES)
    assert reg.holder("com.example.Notes") == B


def test_idempotent_claim_and_same_id_with_new_name() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    reg.claim(A, NOTES)
    reg.claim(AgentRef(id=A.id, name="Nova renamed"), NOTES)
    assert reg.holder("com.apple.Notes") is not None


def test_no_stealing_and_free_release_is_noop() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    with pytest.raises(ClaimError):
        reg.release(B, "com.apple.Notes")
    assert reg.holder("com.apple.Notes") == A
    reg.release(A, "com.apple.Safari")


def test_release_agent_frees_only_that_agent() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    reg.claim(A, SAFARI)
    reg.claim(B, OTHER_NOTES)
    assert sorted(reg.release_agent(A)) == ["com.apple.Notes", "com.apple.Safari"]
    assert reg.claims() == {"com.example.Notes": B}


def test_claims_returns_a_copy() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    reg.claims().clear()
    assert reg.holder("com.apple.Notes") == A


@pytest.mark.parametrize(("agent", "app"), [("agt_x", NOTES), (A, "com.apple.Notes")])
def test_type_checks(agent: Any, app: Any) -> None:
    with pytest.raises(TypeError):
        ClaimRegistry().claim(agent, app)


def test_concurrent_claims_never_double_hold() -> None:
    reg = ClaimRegistry()
    agents = [AgentRef(id=AgentId(f"agt_{i}"), name=str(i)) for i in range(8)]
    wins = [0] * 8
    errors: list[str] = []

    def worker(i: int) -> None:
        for _ in range(1000):
            try:
                reg.claim(agents[i], NOTES)
            except ClaimConflict:
                continue
            holder = reg.holder("com.apple.Notes")
            if holder is None or holder.id != agents[i].id:
                errors.append(f"agent {i} claimed but holder is {holder}")
            wins[i] += 1
            reg.release(agents[i], "com.apple.Notes")

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sum(wins) > 0
    assert reg.claims() == {}
