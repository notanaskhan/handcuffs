"""F194 (contract D2, D4, D5; Rev 1 items 1, 7, 8): the resolver's keys re-bind, the barrier's judged focus,
and the ticket's focus fingerprint."""

from types import SimpleNamespace
from typing import Any

from hc.core.action import Action, Verb
from hc.core.ids import AgentId
from hc.core.refs import AgentRef
from hc.observe.table import ElementTable, Row
from hc.safety import ticket_body
from hc.session.refocus import Judged, WaitBarrier
from hc.session.resolver import ShownResolver
from unit.session.run_support import action

TURN_FP, BAR = "fp_00000000000000e9", "fp_00000000000000e3"
WEB = Row(
    "e9",
    "AXWebArea",
    "Page",
    flags=frozenset({"enabled", "focused"}),
    fingerprint=TURN_FP,
    container="none",
    in_web=True,
    window_default_button=False,
)
ADDRESS = Row(
    "e3",
    "AXTextField",
    "Address",
    "",
    flags=frozenset({"enabled", "editable"}),
    fingerprint=BAR,
    container="none",
    in_web=False,
    window_default_button=False,
)
FRESH = Row(
    "e3",
    "AXTextField",
    "Address",
    "youtube.com",
    flags=frozenset({"enabled", "editable", "focused"}),
    fingerprint=BAR,
    container="none",
    in_web=False,
    window_default_button=False,
)
OTHER_AGENT = AgentRef(id=AgentId("agt_other"), name="other")


def stale(*rows: Row) -> ShownResolver:
    resolver = ShownResolver()
    table = rows or (ADDRESS, WEB)
    resolver.load(
        ElementTable(41, "Chrome", None, True, "ok", "ax_rich", table), frozenset(r.ref for r in table)
    )
    resolver.after(action(Verb.TAP, "e3"))
    assert resolver.focused() is None and resolver.focus_stale
    return resolver


def keys(combo: str = "return") -> Action:
    return action(Verb.KEYS, combo=combo)


def test_rebind_is_seen_by_focused_until_after() -> None:
    resolver, k = stale(), keys()
    resolver.rebind_keys_focus(k, FRESH, modal=False, consent=False)
    seen = resolver.focused()
    assert seen is not None and seen.label == "Address" and seen.value == "youtube.com"
    assert resolver.focus_stale  # the turn's mark stays
    resolver.after(k)
    assert resolver.focused() is None and resolver.focus_stale and resolver.keys_focus(k) is None


def test_after_of_any_action_ends_it() -> None:
    for verb, kw in (
        (Verb.SCROLL, {"direction": "down", "amount": 1}),
        (Verb.LOOK, {}),
        (Verb.SAY, {"text": "x"}),
    ):
        resolver, k = stale(), keys()
        resolver.rebind_keys_focus(k, FRESH, modal=False, consent=False)
        resolver.after(action(verb, **kw))
        assert resolver.focused() is None and resolver.keys_focus(k) is None


def test_keys_focus_only_for_the_same_action_id() -> None:
    resolver, k = stale(), keys()
    resolver.rebind_keys_focus(k, FRESH, modal=False, consent=False)
    assert resolver.keys_focus(k) == BAR
    assert resolver.keys_focus(keys()) is None  # another id


def test_non_keys_verbs_are_ignored() -> None:
    for act in (
        action(Verb.TAP, "e3"),
        action(Verb.PUT, "e3", text="x", at="end"),
        action(Verb.PICK, "e3", item="x"),
        action(Verb.SCROLL, direction="down", amount=1),
    ):
        resolver = stale()
        resolver.rebind_keys_focus(act, FRESH, modal=False, consent=False)
        assert resolver.focused() is None


def test_none_row_stores_nothing() -> None:
    resolver, k = stale(), keys()
    resolver.rebind_keys_focus(k, None, modal=False, consent=False)
    assert resolver.focused() is None and resolver.keys_focus(k) is None


def test_load_and_clear_end_it() -> None:
    resolver, k = stale(), keys()
    resolver.rebind_keys_focus(k, FRESH, modal=False, consent=False)
    resolver.load(ElementTable(42, "Chrome", None, True, "ok", "ax_rich", (ADDRESS,)), frozenset({"e3"}))
    assert resolver.keys_focus(k) is None and resolver.focused() is None  # ADDRESS isn't focused
    resolver.rebind_keys_focus(k, FRESH, modal=False, consent=False)
    resolver.clear()
    assert resolver.keys_focus(k) is None and resolver.focused() is None


def test_grant_view_and_consent_or_the_fresh_table() -> None:
    resolver, k = stale(), keys()
    assert resolver.grant_view() is False
    resolver.rebind_keys_focus(k, FRESH, modal=False, consent=True)  # a cue in the fresh table
    assert resolver.grant_view() is True
    seen = resolver.focused()
    assert seen is not None and seen.context == "consent"
    resolver.rebind_keys_focus(k, FRESH, modal=True, consent=False)
    assert resolver.grant_view() is True


def test_grant_view_and_consent_keep_the_turn_flags() -> None:
    # M22: a cue in the turn's table still counts when the fresh table shows none
    cue = Row(
        "e20",
        "AXStaticText",
        "Chrome wants to access your camera",
        fingerprint="fp_0000000000000020",
        container="none",
    )
    resolver, k = stale(ADDRESS, WEB, cue), keys()
    resolver.rebind_keys_focus(k, FRESH, modal=False, consent=False)
    seen = resolver.focused()
    assert resolver.grant_view() is True and seen is not None and seen.context == "consent"


def test_put_focus_rebind_untouched() -> None:
    resolver = stale()
    put = action(Verb.PUT, "e3", text="x", at="end")
    resolver.rebind_put_focus(put, BAR)
    assert resolver.put_focus(put) == BAR and resolver.focused() is None  # ADR 0056: focused() stays stale
    resolver.rebind_keys_focus(put, FRESH, modal=False, consent=False)
    assert resolver.focused() is None


def test_other_agent_never_sets_or_sees_it() -> None:
    resolver, k = stale(), keys()
    resolver.rebind_keys_focus(k, FRESH, modal=False, consent=False)
    twin = Action(
        id=k.id, agent=OTHER_AGENT, app=k.app, verb=k.verb, target=None, args=k.args, turn=k.turn, line_no=1
    )
    assert resolver.keys_focus(twin) is None
    barrier = WaitBarrier()
    barrier.rebound(k, BAR)
    judged = Judged(41, None, TURN_FP)
    assert barrier.judged_for(twin, judged) is judged


# --- the barrier (Rev 1 item 1): what a held keys action is re-checked against after its card -------------


def test_barrier_remembers_the_rebound_focus_for_that_action_only() -> None:
    barrier, k, other = WaitBarrier(), keys(), keys()
    judged = Judged(41, None, TURN_FP)
    barrier.rebound(k, BAR)
    assert barrier.judged_for(other, judged) is judged  # unchanged, never None (M25)
    barrier.remember(k, judged)
    barrier.remember(other, judged)
    assert barrier.take(k) == Judged(41, None, BAR)
    assert barrier.take(other) == judged


def test_barrier_take_marks_the_confirming_action_once() -> None:
    barrier, k = WaitBarrier(), keys()
    barrier.remember(k, Judged(41, None, TURN_FP))
    barrier.take(k)
    assert barrier.confirming(k) is True and barrier.confirming(k) is False


def test_barrier_reset_clears_the_f194_state() -> None:
    barrier, k = WaitBarrier(), keys()
    barrier.rebound(k, BAR)
    barrier.quiet = True
    barrier.take(k)
    barrier.reset()
    judged = Judged(41, None, TURN_FP)
    assert (
        barrier.judged_for(k, judged) is judged and barrier.quiet is False and barrier.confirming(k) is False
    )


# --- the ticket (D5) ---


def focus_fp(resolver: ShownResolver, act: Any) -> str | None:
    return ticket_body._focus_fp(act, SimpleNamespace(resolver=resolver))  # type: ignore[arg-type]


def test_ticket_reads_keys_focus_only_when_bound() -> None:
    fresh_turn = ShownResolver()
    fresh_turn.load(
        ElementTable(41, "Chrome", None, True, "ok", "ax_rich", (ADDRESS, WEB)), frozenset({"e3", "e9"})
    )
    assert focus_fp(fresh_turn, keys()) == TURN_FP  # not stale, not re-bound: as today
    resolver, k = stale(), keys()
    assert focus_fp(resolver, k) is None  # stale and not re-bound: as today
    resolver.rebind_keys_focus(k, FRESH, modal=False, consent=False)
    assert focus_fp(resolver, k) == BAR  # the fresh focus, never the turn's (M15)
    assert focus_fp(resolver, keys()) is None  # another keys action: today's stale view
