"""F050/F051 (docs/sprints/F050.md § 1 G3, § 11.6, § 11.10): the step check's verdict on one fresh
observation, and the run's gen floor (§ 11.1). Pure: no link, no session."""

from typing import Any, get_args

import pytest

from hc.core.action import Verb
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED, STALE_TARGET, UNREACHABLE
from hc.session.observe_once import GenFloor
from hc.session.refocus import Judged
from hc.session.step_check import STEP_VERBS, StepVerdict, verdict
from hc.wire.observe import ObservationBody
from unit.session.run_support import action, element, observation

E8 = "fp_0000000000000008"
FOCUSED = "fp_0000000000000007"
ROWS = [
    element("e5", "AXButton", "Send"),
    element("e7", "AXTextArea", None, flags=("enabled", "focused", "editable")),
    element("e8", "AXButton", "Bold"),
]
TURN_GEN = 41
JUDGED = Judged(TURN_GEN, E8, FOCUSED)
TAP = action(Verb.TAP, "e8")


def body(**update: Any) -> ObservationBody:
    fresh = observation(elements=ROWS).body.model_copy(update={"gen": TURN_GEN + 1})
    return fresh.model_copy(update=update)


def check(got: ObservationBody | None, *, judged: Judged | None = JUDGED, act: Any = TAP,
          pid: int | None = 4242, waited: bool = False) -> StepVerdict:  # fmt: skip
    return verdict(got, judged, act, bundle="com.apple.Notes", pid=pid, waited=waited)


def test_step_verbs_are_the_act_verbs_that_need_the_app_on_screen() -> None:
    assert frozenset({Verb.TAP, Verb.PUT, Verb.KEYS, Verb.SCROLL, Verb.PICK}) == STEP_VERBS  # never launch


def test_the_same_screen_passes() -> None:
    assert check(body()) == StepVerdict(None, None)


def test_no_observation_is_recheck_failed() -> None:
    assert check(None).rule == RECHECK_FAILED


REACH = [code for code in get_args(ObservationBody.model_fields["reach"].annotation) if code != "ok"]


@pytest.mark.parametrize("code", REACH)
def test_reach_not_ok_is_unreachable_with_its_code(code: str) -> None:
    app = observation().body.app
    if code == "not_running":
        app = app.model_copy(update={"pid": None})
    got = check(body(reach=code, elements=[], app=app, window=None, app_language=None))
    assert got == StepVerdict(UNREACHABLE, code)  # carried in the verdict, never kept


def test_unreachable_wins_after_a_wait_too() -> None:
    assert check(body(reach="off_stage", elements=[], window=None), waited=True).rule == UNREACHABLE


@pytest.mark.parametrize("update", [
    {"gen": TURN_GEN}, {"gen": TURN_GEN - 1},
], ids=["equal gen", "older gen"])  # fmt: skip
def test_not_newer_is_recheck_failed(update: dict[str, Any]) -> None:
    assert check(body(**update)).rule == RECHECK_FAILED


def test_another_process_or_bundle_is_recheck_failed_and_never_adopted() -> None:
    other = observation().body.app.model_copy(update={"pid": 5151})
    assert check(body(app=other)).rule == RECHECK_FAILED
    assert check(body(), pid=None).rule == RECHECK_FAILED
    assert (
        verdict(body(), JUDGED, TAP, bundle="com.apple.TextEdit", pid=4242, waited=False).rule
        == RECHECK_FAILED
    )


def test_the_target_gone_is_stale_target_and_after_a_wait_focus_moved() -> None:
    gone = body(elements=[e for e in body().elements if e.ref != "e8"])
    assert check(gone) == StepVerdict(STALE_TARGET, None)
    assert check(gone, waited=True).rule == FOCUS_MOVED  # F179/F183 behaviour unchanged


def test_a_twin_is_stale_target() -> None:
    twin = observation(elements=[element("e9", "AXButton", "Bold", fp=E8)]).body.elements
    assert check(body(elements=[*body().elements, *twin])).rule == STALE_TARGET


def test_matched_by_fingerprint_never_by_ref() -> None:  # mutant M19
    moved = [e.model_copy(update={"fingerprint": "fp_00000000000000ee"}) if e.ref == "e8" else e
             for e in body().elements]  # fmt: skip
    assert check(body(elements=moved)).rule == STALE_TARGET  # e8 is still there, with another fingerprint
    renamed = [e.model_copy(update={"ref": "e30"}) if e.ref == "e8" else e for e in body().elements]
    assert check(body(elements=renamed)) == StepVerdict(None, None)  # same fingerprint, another ref


def test_truncated_walks() -> None:  # § 11.6, mutant M31
    gone = [e for e in body().elements if e.ref != "e8"]
    assert check(body(elements=gone, truncated=True)).rule == RECHECK_FAILED  # absence not proven
    twin = observation(elements=[element("e9", "AXButton", "Bold", fp=E8)]).body.elements
    assert check(body(elements=[*body().elements, *twin], truncated=True)).rule == STALE_TARGET
    assert check(body(truncated=True)) == StepVerdict(None, None)


def test_focus_is_only_judged_after_a_wait() -> None:
    moved = [e.model_copy(update={"flags": ["enabled"]}) if e.ref == "e7" else e for e in body().elements]
    assert check(body(elements=moved)) == StepVerdict(None, None)  # a step may move focus (client row 16)
    assert check(body(elements=moved), waited=True).rule == FOCUS_MOVED


def test_an_untargeted_step_needs_no_fingerprint() -> None:
    keys = action(Verb.KEYS, None, combo="cmd+b")
    assert check(body(elements=[]), act=keys, judged=Judged(TURN_GEN, None, FOCUSED)) == StepVerdict(
        None, None
    )


def test_a_judged_snapshot_without_a_gen_or_target_is_recheck_failed() -> None:
    assert check(body(), judged=None).rule == RECHECK_FAILED
    assert check(body(), judged=Judged(None, E8, FOCUSED)).rule == RECHECK_FAILED
    assert check(body(), judged=Judged(TURN_GEN, None, FOCUSED)).rule == RECHECK_FAILED


# --- the gen floor (§ 11.1) ---------------------------------------------------------------------------------


def test_the_floor_accepts_only_strictly_newer_gens() -> None:  # mutant M17 (`>=`)
    floor = GenFloor()
    assert floor.accept(41) and floor.floor == 41
    assert not floor.accept(41) and not floor.accept(40)
    assert floor.accept(42) and floor.floor == 42
