"""F069 § 3.1 (mutant M11): the per-agent overlay state keeps the cursor and the notice together."""

from hc.act import bring_forward as bf
from hc.act.overlay_state import COORD_MAX, OverlayState, cursor_point
from hc.wire.common import Point

P = Point(x=10, y=20)


def test_centre_of_a_frame() -> None:
    assert cursor_point((1, 1, 10, 10)) == Point(x=6, y=6)
    assert cursor_point((100, 200, 31, 7)) == Point(x=115, y=203)
    assert cursor_point((-50, -50, 0, 0)) == Point(x=-50, y=-50)
    assert cursor_point(None) is None


def test_clamped_to_the_schema() -> None:
    assert cursor_point((COORD_MAX, COORD_MAX, 1000, 1000)) == Point(x=COORD_MAX, y=COORD_MAX)
    assert cursor_point((-COORD_MAX, 5, -10, 0)) == Point(x=-COORD_MAX, y=5)


def test_a_move_keeps_the_notice_and_a_notice_keeps_the_cursor() -> None:
    state = OverlayState()
    assert state.noticed("agt_a", "Bringing Notes forward").cursor is None
    moved = state.moved("agt_a", P)
    assert (moved.cursor, moved.notice) == (P, "Bringing Notes forward")
    cleared = state.noticed("agt_a", None)
    assert (cleared.cursor, cleared.notice) == (P, None)


def test_hide_clears_only_the_cursor_and_keeps_the_last_point() -> None:
    state = OverlayState()
    state.moved("agt_a", P)
    state.noticed("agt_a", "n")
    hidden = state.hidden("agt_a")
    assert (hidden.cursor, hidden.notice, hidden.last) == (None, "n", P)


def test_agents_are_separate() -> None:
    state = OverlayState()
    state.moved("agt_a", P)
    assert state.of("agt_b").cursor is None and state.of("agt_b").last is None


def test_the_message_carries_the_whole_state() -> None:
    message = bf.overlay_message("agt_a", "n", "msg_" + "0" * 24, 1, cursor=P)
    assert message.agent == "agt_a" and message.type == "overlay"
    assert (message.body.cursor, message.body.notice, message.body.colour) == (P, "n", bf.OVERLAY_COLOUR)
    assert bf.overlay_message("agt_a", None, "msg_" + "0" * 24, 1).body.cursor is None
