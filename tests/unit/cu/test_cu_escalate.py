"""ADR 0086: escalate on failure, not by default. After `escalate_after` failed batches in a row the recovery
role's model takes over the task from a fresh screenshot, at most once per task; the next task starts on the
planner again. Spend and the ending role are reported per role."""

from types import SimpleNamespace
from typing import Any

import pytest

from hc.cu import escalate
from hc.cu.loop import CuTask
from hc.providers.computer_use import CuResult
from unit.cu.cu_support import CuRun, FakeCu, call, facts, play, rig


def click(n: int) -> tuple[dict[str, Any], ...]:
    return (call("left_click", n, coordinate=[5, 5]),)


def roles(planner: FakeCu, recovery: FakeCu, after: int = 2) -> FakeCu:
    recovery.model = "claude-opus-5-6"
    planner.recovery, planner.escalate_after = recovery, after  # type: ignore[attr-defined]
    return planner


@pytest.mark.asyncio
async def test_two_failed_batches_hand_the_task_to_the_recovery_model() -> None:
    recovery = FakeCu("Done.")
    planner = roles(FakeCu(click(1), click(2), "never asked"), recovery)
    run = await play(rig(planner, hits=["refused", "refused"]))
    assert len(planner.sent) == 2 and len(recovery.sent) == 1
    first = recovery.sent[0]
    assert (first.text or "").startswith(escalate.RECOVERY_NOTE) and "Task:" in (first.text or "")
    assert first.image is not None and first.results == ()  # a fresh look, a fresh history
    assert run.code == 0
    assert any("recovery: cost" in line for line in run.out)
    assert any("planner: cost" in line for line in run.out)


def moving(run: CuRun) -> CuRun:
    """Every screenshot differs (the screen moved after each step)."""
    send = run.link.send
    shots = iter(range(1, 100))

    async def moved(message: Any) -> None:
        if message.type == "screen":
            run.link.image = "AAAA" * (1 + next(shots))
        await send(message)

    run.link.send = moved  # type: ignore[method-assign]
    return run


@pytest.mark.asyncio
async def test_a_success_resets_the_count_so_no_escalation() -> None:
    recovery = FakeCu("never asked")
    planner = roles(FakeCu(click(1), click(2), click(3), "Done."), recovery)
    run = await play(moving(rig(planner, hits=["refused", facts(), "refused"])))
    assert recovery.sent == [] and len(planner.sent) == 4 and run.code == 0


@pytest.mark.asyncio
async def test_without_a_recovery_provider_nothing_changes() -> None:
    planner = FakeCu(click(1), click(2), "Done.")
    run = await play(rig(planner, hits=["refused", "refused"]))
    assert len(planner.sent) == 3 and run.code == 0


@pytest.mark.asyncio
async def test_a_long_task_that_keeps_moving_is_not_cut_at_three_turns() -> None:
    planner = FakeCu(*[click(n) for n in range(6)], "Done.")
    run = await play(moving(rig(planner)))
    assert len(planner.sent) == 7 and run.code == 0


def test_at_most_one_escalation_per_task_and_a_new_task_starts_on_the_planner() -> None:
    recovery = FakeCu()
    planner = roles(FakeCu(), recovery, after=1)
    esc = escalate.Escalation(planner)
    bad = [CuResult("t", None, text="x", is_error=True)]
    assert esc.after_batch(bad, unchanged=False) and esc.role == "recovery" and esc.provider is recovery
    assert not esc.after_batch(bad, unchanged=False) and not esc.after_batch(bad, unchanged=True)
    fresh = CuTask(planner)
    assert fresh.roles.role == "planner" and fresh.provider is planner


def test_no_change_counts_as_a_failure_and_a_bad_setting_falls_back() -> None:
    planner = roles(FakeCu(), FakeCu(), after=2)
    esc = escalate.Escalation(planner)
    ok = [CuResult("t", None, text="done")]
    assert not esc.after_batch(ok, unchanged=True) and esc.after_batch(ok, unchanged=True)
    planner.escalate_after = 99  # type: ignore[attr-defined]
    assert escalate.Escalation(planner).after == escalate.DEFAULT_AFTER


@pytest.mark.asyncio
async def test_cu_end_names_the_role_and_the_recovery_share() -> None:
    recovery = FakeCu("Done.")
    planner = roles(FakeCu(click(1), click(2)), recovery)
    run = rig(planner, hits=["refused", "refused"])
    rows: list[tuple[dict[str, int], str | None]] = []

    class Diag:
        def cu_end(self, *, agent: Any, run: str, counts: dict[str, int], role: str | None = None) -> None:
            rows.append((counts, role))

        def cu_step(self, **_: Any) -> None:
            return None

    task = CuTask(planner)
    from hc.providers.computer_use import CuUsage

    task.roles.spend().add(CuUsage(1000, 100), 5)
    task.roles.escalated = True
    task.roles.spend().add(CuUsage(1000, 100), 7)
    task.finish(run.session, SimpleNamespace(out=lambda _: None), SimpleNamespace(diag=Diag(), run="0" * 16))
    counts, role = rows[0]
    assert role == "recovery" and counts["escalated"] == 1 and counts["turns"] == 2
    assert counts["recovery_turns"] == 1 and counts["model_ms"] == 12
    assert counts["cost_micro_usd"] == counts["recovery_cost_micro_usd"] + task.spend.micro_usd()
    assert counts["recovery_cost_micro_usd"] == 2 * task.spend.micro_usd()  # Opus 5.6 costs twice Sonnet 5.6


@pytest.mark.asyncio
async def test_a_task_that_already_sent_is_never_handed_to_the_recovery_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security pass M3: a second model never takes over after a send went out (it could send again)."""
    from hc.cu import send_hold

    monkeypatch.setattr(send_hold, "posted", lambda session: 1)
    recovery = FakeCu("never asked")
    planner = roles(FakeCu(click(1), click(2), "Done."), recovery)
    await play(rig(planner, hits=["refused", "refused"]))
    assert recovery.sent == []


def test_posted_sends_are_counted_per_session() -> None:
    from types import SimpleNamespace

    from hc.cu import send_hold

    class S:
        pass

    session = S()
    send = SimpleNamespace(decision=SimpleNamespace(rule_ids=("always_confirm.send",), reasons=()))
    other = SimpleNamespace(decision=SimpleNamespace(rule_ids=(), reasons=("note:return.search",)))
    send_hold.spend(session, other, "done")  # type: ignore[arg-type]
    send_hold.spend(session, send, "not_sent")  # type: ignore[arg-type]
    assert send_hold.posted(session) == 0
    send_hold.spend(session, send, "failed")  # type: ignore[arg-type]
    assert send_hold.posted(session) == 1 and send_hold.is_send(send)  # type: ignore[arg-type]
