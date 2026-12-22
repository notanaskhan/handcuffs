"""F051 (docs/sprints/F050.md § 3 B1-B8, B16; Rev 2 § 11.1, 11.3, 11.5, 11.9, 11.10): in armed Live every
act step observes the app right before it is gated, never from a cache; a step that isn't reachable is not
acted and ends the run with the reach line (exit 4).

The step_support rig: a real ActSender, Gate, Dispatcher and ticket issuer; a fake client answering observes
(gen 41 + i) and acts by script; FakeClock; no socket, no model.
"""

import gc
import json
from typing import Any, get_args

import pytest

from hc.safety.focus_moved import RECHECK_FAILED, UNREACHABLE
from hc.session import observe_text
from hc.session import run_text as text
from hc.session.observe_once import GenFloor
from hc.wire.codec import Observation, parse
from hc.wire.observe import Element, ObservationBody
from unit.session.run_support import observation
from unit.session.step_support import Turns, at, live_rig, play, unreachable


@pytest.fixture(autouse=True)
def _one_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    """web-act: a moved focus or a failed re-check now re-plans from a fresh look (within the stale cap);
    these tests pin the first turn's refusal, so the cap is 0 here (the re-plan: test_replan_wait.py)."""
    from hc.session import run_loop

    monkeypatch.setattr(run_loop, "MAX_STALE_REPLANS", 0)


pytestmark = pytest.mark.asyncio
REACH = [code for code in get_args(ObservationBody.model_fields["reach"].annotation) if code != "ok"]


async def test_the_reach_list_has_a_line_for_every_code() -> None:
    for code in REACH:
        assert observe_text.reach_line(code, "Notes")


# --- B1 (F051-1): reach flips between two steps -------------------------------------------------------------


@pytest.mark.parametrize("code", REACH)
async def test_reach_flips_between_two_steps(code: str) -> None:
    run = live_rig(change=at(2, unreachable(code)))
    done = await play(run, ["tap e8", "tap e9"])
    assert done.code == observe_text.EXIT_UNREACHABLE
    assert run.link.types() == ["observe", "observe", "act", "observe"]  # step 2 observed, never acted
    assert len(run.link.act_messages()) == 1
    assert done.err[-1] == observe_text.reach_line(code, "Notes")
    denied = [line for line in run.printed if line.startswith("denied: ")]
    records = [r for r in run.records() if r.get("event") == "denied"]
    assert len(denied) == 1 and denied[0].startswith(f"denied: {UNREACHABLE}  [cli · Notes] tap e9")
    assert len(records) == 1 and records[0]["rule_ids"] == [UNREACHABLE]
    assert code not in json.dumps(records[0])  # the record carries no reach code
    assert run.printed.index(denied[0]) < run.printed.index(json.dumps(records[0], sort_keys=True,
                                                                       ensure_ascii=True,
                                                                       separators=(",", ":")))  # fmt: skip
    assert len(done.provider.requests) == 1  # mutant M24: unreachable never re-plans


async def test_an_unreachable_step_mints_no_ticket(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.safety.tickets import TicketIssuer

    minted: list[Any] = []
    real = TicketIssuer.issue

    def issue(self: TicketIssuer, *args: Any, **kwargs: Any) -> Any:
        ticket = real(self, *args, **kwargs)
        minted.append(ticket)
        return ticket

    monkeypatch.setattr(TicketIssuer, "issue", issue)
    run = live_rig(change=at(2, unreachable("off_stage")))
    decided: list[str] = []
    decide = run.session.gate.decide

    async def spy(action: Any, ctx: Any) -> Any:
        decided.append(str(action.target))
        return await decide(action, ctx)

    monkeypatch.setattr(run.session.gate, "decide", spy)
    await play(run, ["tap e8", "tap e9"])
    assert len(minted) == 1 and decided == ["e8"]  # mutant M5: no gate call and no ticket for step 2


# --- B2/B3 (F051-2): every step observes before its act, with no reuse window ------------------------------


async def test_every_step_observes_before_its_act() -> None:
    run = live_rig()
    done = await play(run, ["tap e8", "tap e9", "tap e12"])
    assert done.code == text.EXIT_OK, done.err
    assert run.link.types() == ["observe", "observe", "act", "observe", "act", "observe", "act"]


async def test_no_reuse_window_two_steps_at_the_same_instant() -> None:
    run = live_rig()
    await play(run, ["tap e8", "tap e9"])  # FakeClock: no time passes between the two steps (mutant M4)
    stamps = [m.ts_ns for m in run.link.observe_messages()]
    assert len(stamps) == 3 and stamps[1] == stamps[2]


async def test_every_step_observe_is_a_step_observe() -> None:  # B23
    run = live_rig()
    await play(run, ["tap e8", "tap e9"])
    assert [m.body.step for m in run.link.observe_messages()] == [False, True, True]


# --- B4 (F051-3): one observe span per step, naming its action ----------------------------------------------


async def test_one_observe_span_per_step() -> None:
    run = live_rig()
    await play(run, ["tap e8", "tap e9", "tap e12"])
    rows = run.spans.rows
    observes = [i for i, r in enumerate(rows) if r.get("span") == "observe"]
    assert len(observes) == 4 and "action" not in rows[observes[0]]
    acts = [m.body.action_id for m in run.link.act_messages()]
    assert [str(rows[i]["action"]) for i in observes[1:]] == acts  # mutant M14
    for action_id in acts:
        observe = next(i for i, r in enumerate(rows) if r.get("span") == "observe"
                       and str(r.get("action")) == action_id)  # fmt: skip
        dispatch = next(i for i, r in enumerate(rows) if r.get("span") == "dispatch"
                        and str(r.get("action")) == action_id)  # fmt: skip
        assert observe < dispatch
    for i in observes:
        assert set(rows[i]) <= {"agent", "span", "ms", "app", "outcome", "action"}
        assert "Bold" not in json.dumps(rows[i], default=str)


# --- B5: the client's own `unreachable` (the app moved after an ok step observe) ----------------------------


async def test_client_unreachable_after_an_ok_step_observe() -> None:
    """web-act: a client `unreachable` right after a step that didn't move the app itself may be the user
    taking over: it ends with a plain line (security pass HIGH), never fighting them."""
    run = live_rig(results=[("refused", "unreachable")])
    done = await play(run, ["tap e8", "tap e9"])
    assert "result: refused (unreachable)" in run.printed
    assert done.code == text.EXIT_TURN and done.err[-1] == f"[cli · Notes] {text.TRANSIENT_AGAIN}"
    assert run.link.types() == ["observe", "observe", "act"]  # line 2 never submitted


# --- B6: a stop during the step observe wins ----------------------------------------------------------------


async def test_a_stop_during_the_step_observe_wins() -> None:
    run = live_rig()

    def stop_then_same(i: int, body: ObservationBody) -> ObservationBody:
        if i == 1:
            run.session.stop_switch.stop("gesture")
        return body

    run.link.change = stop_then_same
    done = await play(run, ["tap e8", "tap e9"])
    assert done.code == text.EXIT_STOPPED
    assert run.link.act_messages() == [] and UNREACHABLE not in run.denied_rules()


# --- B7, B8: launch, Rehearsal and unarmed Live -------------------------------------------------------------


async def test_launch_is_not_step_checked() -> None:
    run = live_rig()
    await play(run, ['launch "Safari"'])
    assert run.link.types().count("observe") == 1  # mutant M11


@pytest.mark.parametrize("live", [False])
async def test_rehearsal_has_no_step_observe(live: bool) -> None:
    run = live_rig(live=live)
    done = await play(run, ["tap e8", "tap e9"])
    assert done.code == text.EXIT_OK and run.link.types() == ["observe"]  # mutant M12


async def test_unarmed_live_has_no_step_observe(monkeypatch: pytest.MonkeyPatch) -> None:
    run = live_rig()
    monkeypatch.setattr(run.session._dispatcher, "_armed", lambda: False)
    await play(run, ["tap e8", "tap e9"])
    assert run.link.types() == ["observe"]


# --- B16, B30: Private mode and unknown refs ----------------------------------------------------------------


async def test_private_mode_step_observes_carry_the_private_app() -> None:
    run = live_rig(private=True)
    await play(run, ["tap e8"])
    observes = run.link.observe_messages()
    assert len(observes) == 2 and {m.body.private_app for m in observes} == {"com.apple.Notes"}


async def test_an_unknown_ref_sends_no_step_observe() -> None:  # mutant M25
    run = live_rig()
    await play(run, ["tap e99"])
    assert run.link.types() == ["observe"]


# --- B19, B21: no stale observation reuse (§ 11.1) ----------------------------------------------------------


def stale_copy(run: Any) -> Observation:
    """Step 1's own observation again (gen 42): newer than the judged gen 41, so only the run's gen floor (42
    already taken) keeps it from passing step 2's check (mutant M17: no floor, or `>=`)."""
    reply = run.link.reply
    return reply.model_copy(update={"body": reply.body.model_copy(update={"gen": reply.body.gen + 1})})


async def test_a_duplicated_observation_before_step_2_never_passes() -> None:
    run = live_rig(change=lambda i, body: None if i == 2 else body)
    run.link.before_reply[2] = [stale_copy(run)]
    done = await play(run, ["tap e8", "tap e9"])
    # web-act: step 2's refusal re-plans (a verified step 1 restarts the stale count) instead of ending
    assert run.denied_rules()[0] == RECHECK_FAILED  # mutant M17
    assert done.err[0] == f"[cli · Notes] {text.replanning(2, 1)}"


async def test_a_duplicate_followed_by_a_newer_one_uses_the_newer() -> None:
    run = live_rig()
    run.link.before_reply[2] = [stale_copy(run)]
    done = await play(run, ["tap e8", "tap e9"])
    assert done.code == text.EXIT_OK and len(run.link.act_messages()) == 2


async def test_a_queued_observation_is_drained_before_the_step_observe() -> None:
    run = live_rig()
    floor = GenFloor()

    def queue_stale() -> None:
        run.link.inbox._queue.put_nowait(stale_copy(run))

    run.link.after_act[0] = queue_stale
    done = await play(run, ["tap e8", "tap e9"], floor=floor)
    assert done.code == text.EXIT_OK and floor.drained == 1 and floor.floor == 43


# --- B22: a frontmost switch is refused by the client (row 11 against the turn) -----------------------------


async def test_a_client_focus_changed_after_a_tap_ends_the_turn() -> None:
    """web-act (security pass HIGH): focus_changed after a step that didn't move the focus itself may be the
    user taking over: it ends with a plain line and no re-plan."""
    run = live_rig(results=[("verified", None), ("refused", "focus_changed")])
    done = await play(run, Turns(["tap e8", "tap e9"], ["tap e9"]))
    assert done.code == text.EXIT_TURN and len(done.provider.requests) == 1
    assert done.err[-1] == f"[cli · Notes] {text.TRANSIENT_AGAIN}"


# --- B24, B25, B27: timeout, lost client, an unknown reach value --------------------------------------------


async def test_a_step_observe_timeout_is_recheck_failed() -> None:
    run = live_rig(change=lambda i, body: None if i == 1 else body)
    done = await play(run, ["tap e8"])
    assert done.code == text.EXIT_TURN and run.link.act_messages() == []
    assert run.denied_rules() == [RECHECK_FAILED]


async def test_a_lost_client_mid_step_exits_6() -> None:
    run = live_rig()

    def lose(i: int, body: ObservationBody) -> ObservationBody | None:
        if i == 1:
            run.link.lost.set()
            return None
        return body

    run.link.change = lose
    done = await play(run, ["tap e8"])
    assert done.code == observe_text.EXIT_NO_OBSERVATION and done.outcome.lost
    assert run.link.act_messages() == [] and run.denied_rules() == [RECHECK_FAILED]


async def test_an_unknown_reach_value_never_enters_and_is_never_echoed() -> None:
    raw = json.loads(json.dumps(observation().model_dump(mode="json")))
    raw["body"]["reach"] = "teleported"
    with pytest.raises(ValueError):
        parse(json.dumps(raw))
    run = live_rig(change=lambda i, body: None if i == 1 else body)  # the forged answer never arrives
    done = await play(run, ["tap e8"])
    assert done.code == text.EXIT_TURN and run.denied_rules() == [RECHECK_FAILED]
    assert "teleported" not in done.text() + json.dumps(run.spans.rows, default=str)


# --- B28, B29, B31: the step check adopts nothing from the step observation ---------------------------------


async def test_the_ticket_names_the_turns_gen_and_fingerprint() -> None:  # mutant M18
    run = live_rig()
    gens: list[int] = []
    begin = run.session.begin_turn

    def spy(table: Any, *args: Any, **kwargs: Any) -> None:
        gens.append(table.gen)
        begin(table, *args, **kwargs)

    run.session.begin_turn = spy  # type: ignore[method-assign]
    loaded: list[int] = []
    after = run.session.resolver.after

    def after_spy(action: Any) -> None:
        loaded.append(run.session.resolver.table_gen())
        after(action)

    run.session.resolver.after = after_spy  # type: ignore[method-assign]
    await play(run, ["tap e8"])
    (act,) = run.link.act_messages()
    assert act.body.gen == 41 and act.body.target is not None
    assert act.body.target.fingerprint == "fp_0000000000000008"
    assert gens == [41] and loaded == [41]


async def test_a_step_observation_changes_neither_language_nor_pid() -> None:  # mutant M29
    run = live_rig(change=at(1, lambda b: b.model_copy(update={"app_language": "de"})))
    await play(run, ["tap e8"])
    assert run.session.ctx.ui_language == "en" and len(run.link.act_messages()) == 1
    other = live_rig(
        change=at(1, lambda b: b.model_copy(update={"app": b.app.model_copy(update={"pid": 5151})}))
    )
    pids: list[Any] = []
    submit = other.session._dispatcher.dispatch

    async def spy(action: Any, ctx: Any) -> Any:
        pids.append(other.session._turn_pid)
        return await submit(action, ctx)

    other.session._dispatcher.dispatch = spy  # type: ignore[method-assign]
    done = await play(other, ["tap e8"])
    assert done.code == text.EXIT_TURN and other.denied_rules() == [RECHECK_FAILED] and pids == []


# --- B32: nothing from a step observation is kept -----------------------------------------------------------


def _held(obj: Any, depth: int, seen: set[int]) -> list[Any]:
    if id(obj) in seen or depth < 0:
        return []
    seen.add(id(obj))
    if isinstance(obj, ObservationBody | Observation | Element):
        return [obj]
    found: list[Any] = []
    if isinstance(obj, dict):
        items: list[Any] = list(obj.values())
    elif isinstance(obj, list | tuple | set | frozenset):
        items = list(obj)
    elif hasattr(obj, "__dict__") and not isinstance(obj, type):
        items = list(vars(obj).values())
    else:
        return []
    for item in items:
        found += _held(item, depth - 1, seen)
    return found


@pytest.mark.parametrize("change", [
    None, at(1, unreachable("off_stage")), at(1, lambda b: b.model_copy(update={"elements": []})),
], ids=["pass", "unreachable", "stale"])  # fmt: skip
async def test_nothing_from_a_step_observation_is_kept(change: Any) -> None:
    run = live_rig(change=change)
    seen: list[Any] = []
    real = run.session.steps.run

    async def spy(*args: Any, **kwargs: Any) -> Any:
        got = await real(*args, **kwargs)
        objs = [run.session, run.session.steps, run.session.barrier, run.session.resolver]
        seen.extend(_held(objs, 3, set()))
        return got

    run.session.steps.run = spy  # type: ignore[method-assign]
    await play(run, ["tap e8"])
    gc.collect()
    assert seen == []
