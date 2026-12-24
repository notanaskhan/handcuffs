"""The fresh observe right before an act step (F050/F051, ADR 0038; F179 (c), ADR 0031; spec B-2, B-8).

In armed Live, `Session.submit` / `submit_confirmed` run `StepCheck.run` after the hold wait and the session's
own refusals, before the gate and before any ticket:
- for every action whose verb becomes a client act that needs the app on screen (`STEP_VERBS`: tap, put,
  keys, scroll, pick; never launch, whose app is expected not to run), every time: no reuse window, no cache;
- and, after a wait (an ask, a wait, a confirm card), for every app-touching action (F179 (c)).
One fresh observation per call, through the session's Sender (`build_observe` stays the only builder), sent
as a step observe (`observe.step`, protocol v1.4: the client keeps its records of the turn's observation, so
its row 11 and 12 still compare against the turn). A confirm step therefore gets two: its step observe before
the gate, and the re-check after the card (the wait lies between them).

`verdict` compares the fresh observation with what the gate judged (`Judged`: the turn's gen and the target's
and focused element's fingerprints), in order:
1. none arrived (timeout, lost, refused) -> `deny.recheck_failed`;
2. reach not ok -> `deny.unreachable`, with the reach code (the run ends with the reach line, exit 4);
3. another bundle or process, or a gen not newer than the judged one -> `deny.recheck_failed`;
4. after a wait only: the focused element must be exactly the judged one -> else `deny.focus_moved`;
5. a targeted action: the judged fingerprint exactly once (never by ref) -> gone or twinned is
   `deny.stale_target` (the run re-plans); after a wait `deny.focus_moved` (F179). Gone from a truncated walk
   isn't proven gone: `deny.recheck_failed`.
A pass adopts nothing: the gen and fingerprints the gate judged stay (the ticket names them; the client
re-verifies by fingerprint in its own walk), and the language, pid and shown table stay the turn's. One
exception (ADR 0056): a put whose fresh observation shows its own target as the one focused element gets that
as its focus (the verdict's `focused`; the session re-binds it for that put only). A second (F194, ADR 0062):
a pass carries the fresh body (`fresh`, never kept) so a stale-focus keys Return or shortcut is judged on its
one focused row (hc.session.fresh_focus.pick, re-bound for that keys action only).
`StepCheck` keeps no observation or result between calls (guardrail tests/guardrails/test_step_reach_static).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace

from hc.act.dispatcher import INPUT_VERBS
from hc.core.action import READ_ONLY_VERBS, Action, Verb
from hc.core.clock import Clock
from hc.core.ids import ActionId
from hc.core.spans import SpanRecorder
from hc.decide.from_action import ScreenChange
from hc.safety.focus_moved import FOCUS_MOVED, FOCUS_NOT_NEEDED, RECHECK_FAILED, STALE_TARGET, UNREACHABLE
from hc.session.observe_once import record_span
from hc.session.refocus import RECHECK_CODES, Judged
from hc.session.stale_lines import Baseline, change
from hc.wire.observe import ObservationBody

STEP_VERBS = INPUT_VERBS - {Verb.LAUNCH, Verb.FILE, Verb.INTEGRATION}  # ADR 0079, 0085: touch no window
StepObserve = Callable[[ActionId], Awaitable[ObservationBody | None]]


@dataclass(frozen=True, slots=True)
class StepVerdict:
    rule: str | None  # None: the step may go on to the gate
    code: str | None = None  # the observation's reach code, for `deny.unreachable` only
    # F061 (Rev 2 § 11.11): the matched target row's `selected` flag, on a pass (not part of the verdict)
    selected: bool | None = field(default=None, compare=False)
    # ADR 0056: the one focused element's fingerprint in this fresh observation, on a pass (None: none or
    # several); a put's focus may be re-bound to it when it is the put's own judged target (session_steps)
    focused: str | None = field(default=None, compare=False)
    # F067 (stale_lines): a structural change since the turn's observation, on a pass between lines only
    change: ScreenChange | None = field(default=None, compare=False)
    # F194: the fresh body itself, on a pass (per call, never kept): a keys action's fresh focus
    fresh: ObservationBody | None = field(default=None, compare=False)


PASS = StepVerdict(None)


def verdict(body: ObservationBody | None, judged: Judged | None, action: Action, *, bundle: str,
            pid: int | None, waited: bool) -> StepVerdict:  # fmt: skip
    if action.verb is Verb.BRING_FORWARD:
        return focus_verdict(body, judged, bundle=bundle, pid=pid)
    if type(body) is not ObservationBody:
        return StepVerdict(RECHECK_FAILED)
    if body.reach != "ok":
        return StepVerdict(UNREACHABLE, body.reach)
    if judged is None or judged.gen is None or pid is None:
        return StepVerdict(RECHECK_FAILED)
    if body.app.bundle_id != bundle or body.app.pid != pid or body.gen <= judged.gen:
        return StepVerdict(RECHECK_FAILED)
    if waited:
        focused = [e.fingerprint for e in body.elements if "focused" in e.flags]
        now_focused = focused[0] if len(focused) == 1 else None
        if len(focused) > 1 or now_focused != judged.focused_fp:
            return StepVerdict(FOCUS_MOVED)
    if action.target is None:
        return PASS
    if judged.target_fp is None:
        return StepVerdict(FOCUS_MOVED if waited else RECHECK_FAILED)
    matched = [e for e in body.elements if e.fingerprint == judged.target_fp]
    if len(matched) == 1:
        focused = [e.fingerprint for e in body.elements if "focused" in e.flags]
        return StepVerdict(None, selected="selected" in matched[0].flags,
                           focused=focused[0] if len(focused) == 1 else None)  # fmt: skip
    matches = len(matched)
    if waited:
        return StepVerdict(FOCUS_MOVED)
    if matches == 0 and body.truncated:
        return StepVerdict(RECHECK_FAILED)  # absence isn't proven: the walk stopped early (§ 11.6)
    return StepVerdict(STALE_TARGET)


def focus_verdict(body: ObservationBody | None, judged: Judged | None, *, bundle: str,
                  pid: int | None) -> StepVerdict:  # fmt: skip
    """F053 (E12): a bring-forward re-checked after its card (never exempt from the barrier). The same app
    and process, newer, still off stage -> go on; on screen now -> not needed; anything else -> refused."""
    if type(body) is not ObservationBody or judged is None or judged.gen is None or pid is None:
        return StepVerdict(RECHECK_FAILED)
    if body.app.bundle_id != bundle or body.app.pid != pid or body.gen <= judged.gen:
        return StepVerdict(RECHECK_FAILED)
    if body.reach in ("off_stage", "off_space", "minimized", "fullscreen"):  # reach-any: still not showing
        return PASS
    return StepVerdict(FOCUS_NOT_NEEDED) if body.reach == "ok" else StepVerdict(RECHECK_FAILED)


def needs_check(action: Action, *, waited: bool, app_touching: frozenset[Verb]) -> bool:
    """Every act step; after a wait, every app-touching action too, but never a read-only verb
    (interact: a `look` or `find` after a `wait` is the fresh look itself; refusing it as `focus_moved`
    ended live runs)."""
    if action.verb in READ_ONLY_VERBS:
        return False
    return action.verb in STEP_VERBS or (waited and action.verb in app_touching)


class StepCheck:
    def __init__(self) -> None:
        self.observe: StepObserve | None = None  # wired per run by run_once (`_reobserver`)
        self.baseline: Baseline | None = None  # F067: the turn observation's summary (run_once, per turn)

    async def run(
        self, judged: Judged | None, action: Action, *, bundle: str, pid: int | None, waited: bool,
        clock: Clock, timing: SpanRecorder | None,
    ) -> StepVerdict:  # fmt: skip
        start = clock.monotonic_ns()
        body = await self._fresh(action)
        got = verdict(body, judged, action, bundle=bundle, pid=pid, waited=waited)
        if got.rule is None and action.verb in STEP_VERBS:  # F067: plan_stale between lines (session_steps)
            got = replace(got, change=change(self.baseline, body, waited=waited), fresh=body)
        if waited:  # F179's span: the re-check after a wait (one per re-check, never for a plain step)
            ms = (clock.monotonic_ns() - start) / 1e6
            code = "error" if got.rule == UNREACHABLE else RECHECK_CODES.get(got.rule, "error")
            record_span(timing, "recheck", ms, app=bundle, outcome=code, agent=action.agent)
        return got

    async def _fresh(self, action: Action) -> ObservationBody | None:
        observe = self.observe
        if observe is None:
            return None
        try:
            return await observe(action.id)
        except Exception:
            return None
