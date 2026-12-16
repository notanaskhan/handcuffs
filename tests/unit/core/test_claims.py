"""F005: app claims registry (docs/sprints/F005.md)."""

import threading
import time
from typing import Any

import pytest

from hc.core.claims import Claim, ClaimConflict, ClaimError, ClaimRegistry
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
    assert sorted(reg.release_all()) == ["com.apple.notes", "com.apple.safari"]  # casefolded keys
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
    assert reg.release(A, "com.apple.Safari") is False
    assert reg.release(A, "com.apple.Notes") is True


def test_release_agent_frees_only_that_agent() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    reg.claim(A, SAFARI)
    reg.claim(B, OTHER_NOTES)
    assert sorted(reg.release_agent(A)) == ["com.apple.notes", "com.apple.safari"]
    assert reg.claims() == {"com.example.notes": Claim(B, OTHER_NOTES)}
    assert reg.claims()["com.example.notes"].app.bundle_id == "com.example.Notes"  # display keeps case


def test_claims_returns_a_copy() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    reg.claims().clear()
    assert reg.holder("com.apple.Notes") == A


@pytest.mark.parametrize(("agent", "app"), [("agt_x", NOTES), (A, "com.apple.Notes")])
def test_type_checks(agent: Any, app: Any) -> None:
    with pytest.raises(TypeError):
        ClaimRegistry().claim(agent, app)


def test_conflict_is_a_claim_error() -> None:
    assert issubclass(ClaimConflict, ClaimError)


def test_relaunched_app_updates_claimed_pid() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    relaunched = AppRef(bundle_id="com.apple.Notes", pid=99, name="Notes")
    reg.claim(A, relaunched)
    assert reg.claimed_app("com.apple.Notes") == relaunched
    assert reg.claimed_app("com.apple.Safari") is None


@pytest.mark.parametrize("bad", ["Notes app", "", "com.apple.Notes\n"])
def test_display_names_are_rejected_not_ignored(bad: str) -> None:
    reg = ClaimRegistry()
    for call in (lambda: reg.release(A, bad), lambda: reg.holder(bad), lambda: reg.claimed_app(bad)):
        with pytest.raises(ValueError):
            call()


def test_conflict_message_escapes_control_characters() -> None:
    reg = ClaimRegistry()
    reg.claim(AgentRef(id=AgentId("agt_evil"), name="Evil\x1b[2J"), NOTES)
    with pytest.raises(ClaimConflict) as info:
        reg.claim(B, NOTES)
    assert "\x1b" not in str(info.value)


# --- F041 rev 2: keys are casefolded ---------------------------------------------------------------------

LOWER_NOTES = AppRef(bundle_id="com.apple.notes", pid=13, name="notes")


def test_mixed_case_claims_conflict() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    with pytest.raises(ClaimConflict) as info:
        reg.claim(B, LOWER_NOTES)
    assert info.value.holder.id == A.id
    assert reg.holder("com.apple.notes") == A
    assert reg.holder("COM.APPLE.NOTES") == A
    assert reg.claimed_app("com.apple.NOTES") == NOTES
    assert list(reg.claims()) == ["com.apple.notes"]


def test_mixed_case_reclaim_by_same_agent_updates_one_entry() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    reg.claim(A, LOWER_NOTES)
    assert reg.claims() == {"com.apple.notes": Claim(A, LOWER_NOTES)}


def test_mixed_case_release() -> None:
    reg = ClaimRegistry()
    reg.claim(A, NOTES)
    with pytest.raises(ClaimError):
        reg.release(B, "COM.apple.notes")
    assert reg.release(A, "com.apple.notes") is True
    assert reg.holder("com.apple.Notes") is None
    reg.claim(B, LOWER_NOTES)
    assert reg.holder("com.apple.Notes") == B


def _hammer(reg: ClaimRegistry) -> tuple[list[str], int, int]:
    agents = [AgentRef(id=AgentId(f"agt_{i}"), name=str(i)) for i in range(8)]
    inside, inside_lock = [0], threading.Lock()
    errors: list[str] = []
    wins, conflicts = [0], [0]
    start = threading.Barrier(len(agents))

    def worker(agent: AgentRef) -> None:
        start.wait()
        for _ in range(1000):
            try:
                reg.claim(agent, NOTES)
            except ClaimConflict:
                with inside_lock:
                    conflicts[0] += 1
                continue
            with inside_lock:
                inside[0] += 1
                if inside[0] != 1:
                    errors.append(f"{inside[0]} agents inside at once")
                wins[0] += 1
            time.sleep(1e-5)  # hold the claim across a thread switch so others really contend
            with inside_lock:
                inside[0] -= 1
            reg.release(agent, "com.apple.Notes")

    threads = [threading.Thread(target=worker, args=(a,)) for a in agents]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors, wins[0], conflicts[0]


def test_concurrent_claims_never_double_hold() -> None:
    errors, wins, conflicts = _hammer(ClaimRegistry())
    assert errors == []
    assert wins > 0 and conflicts > 0, "the race didn't happen; the test proves nothing"


class _NonAtomicRegistry(ClaimRegistry):
    """Check-then-set split by a thread switch: what the lock prevents."""

    def claim(self, agent: AgentRef, app: AppRef) -> None:
        current = self._held.get(app.bundle_id)
        if current is not None and current.agent.id != agent.id:
            raise ClaimConflict(app.bundle_id, current.agent)
        time.sleep(1e-5)
        self._held[app.bundle_id] = Claim(agent, app)

    def release(self, agent: AgentRef, bundle_id: str) -> bool:
        self._held.pop(bundle_id, None)
        return True


def test_race_test_catches_a_non_atomic_registry() -> None:
    errors, _, _ = _hammer(_NonAtomicRegistry())
    assert errors, "the race test must fail for a registry without an atomic check-and-set"


def test_registry_methods_cannot_be_replaced_on_an_instance() -> None:
    import pytest

    registry = ClaimRegistry()
    with pytest.raises(AttributeError):
        registry.holder = lambda bundle_id: None  # type: ignore[method-assign]
