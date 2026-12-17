"""F036: the Session reads the run's LiveState (docs/sprints/F036.md § 1.6). Mode.LIVE only while armed at
turn start; the dispatcher's `armed` is the same reader (re-read per action); labels stay CLI_RUN_PROFILE in
Live; the F030 stale-focus rule and F137's grant class still hold under Live."""

from typing import Any

import pytest

from hc.core.action import Verb
from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.observe.table import ElementTable, Row
from hc.safety.gate import Mode, Outcome
from hc.safety.tickets import TicketKeys
from hc.session.arming import ArmOutcome
from hc.session.live import LiveState
from hc.session.session import CLI_RUN_PROFILE, Session
from hc.session.stop import StopSwitch
from unit.safety.binding import ARM_ID
from unit.session.run_support import action, steady

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
NOTES = AppRef(bundle_id="com.apple.Notes", pid=42, name="Notes")  # a verified pid: ticketable
ROWS = (
    Row("e1", "AXButton", "New Note", fingerprint="fp_00000000000000a1", container="none"),
    Row("e2", "AXButton", "Send", fingerprint="fp_00000000000000a2", container="none"),
    Row("e4", "AXButton", "Allow", fingerprint="fp_00000000000000a4", container="sheet"),
    Row("e5", "AXTextField", "Title", flags=("enabled", "focused"), fingerprint="fp_00000000000000a5",
        container="none"),
)  # fmt: skip
TABLE = ElementTable(7, "Notes", "Shopping", True, "ok", "ax_rich", ROWS)
SHOWN = frozenset({"e1", "e2", "e4", "e5"})


def armed_state() -> LiveState:
    live = LiveState()
    assert live.begin(ArmOutcome(True, None, ARM_ID), stopped=lambda: False)
    return live


def session_with(live: Any, lines: list[str] | None = None) -> Session:
    keys = TicketKeys()
    keys.new_session()
    s = Session(target=NOTES, self_bundle_ids=frozenset(), emit=(lines if lines is not None else []).append,
                tickets=keys.issuer(), clock=FakeClock(), ui_language="en", stop=StopSwitch(),
                live=live)  # fmt: skip
    assert s.claim_target() is None
    return s


def test_default_is_rehearsal_and_never_armed() -> None:
    s = Session(
        target=NOTES, self_bundle_ids=frozenset(), emit=[].append, ui_language="en", stop=StopSwitch()
    )
    s.begin_turn(TABLE, SHOWN, language="en")
    assert s.ctx.mode is Mode.REHEARSAL


def test_unarmed_live_state_keeps_rehearsal() -> None:
    s = session_with(LiveState())
    s.begin_turn(TABLE, SHOWN, language="en")
    assert s.ctx.mode is Mode.REHEARSAL


def test_armed_live_state_makes_the_turn_live_with_the_run_profile() -> None:
    """F030: Live keeps CLI_RUN_PROFILE (Reads+Types on, Sends+Spends off); nothing else in the context
    moves."""
    s = session_with(armed_state())
    before = s.ctx
    s.begin_turn(TABLE, SHOWN, language="en")
    assert s.ctx.mode is Mode.LIVE
    assert s.ctx.labels == CLI_RUN_PROFILE == before.labels
    assert s.labels == CLI_RUN_PROFILE
    assert (s.ctx.allowed_apps, s.ctx.claims, s.ctx.fence_tag) == (
        before.allowed_apps, before.claims, before.fence_tag)  # fmt: skip


@pytest.mark.asyncio
async def test_live_send_press_is_never_plain_allowed() -> None:
    s = session_with(armed_state())
    s.begin_turn(TABLE, SHOWN, language="en")
    steady(s, TABLE)  # F051: the step observe sees the same screen
    done = await s.submit(action(Verb.TAP, "e2", app=NOTES))
    assert done.decision is not None and done.decision.mode is Mode.LIVE
    assert (
        done.decision.outcome is not Outcome.ALLOW
    )  # Sends off: denied or must-confirm, never plain allowed


@pytest.mark.asyncio
async def test_grant_press_confirms_in_live() -> None:
    """F137 (F047 prerequisite 2) under Live: `Allow` in a sheet is confirm_must."""
    s = session_with(armed_state())
    s.begin_turn(TABLE, SHOWN, language="en")
    steady(s, TABLE)  # F051: the step observe sees the same screen
    done = await s.submit(action(Verb.TAP, "e4", app=NOTES))
    assert done.decision is not None and done.decision.outcome in (Outcome.CONFIRM_MUST, Outcome.DENY)
    assert "always_confirm.grant" in done.decision.rule_ids or done.decision.outcome is Outcome.DENY


@pytest.mark.asyncio
async def test_focus_stale_after_action_in_live() -> None:
    """F030 sec (a): after an app-touching action the focus is unknown for the rest of the turn, in Live
    too."""
    s = session_with(armed_state())
    s.begin_turn(TABLE, SHOWN, language="en")
    steady(s, TABLE)  # F051: the step observe sees the same screen
    assert s.resolver.focused() is not None
    await s.submit(action(Verb.TAP, "e1", app=NOTES))
    assert s.resolver.focus_stale and s.resolver.focused() is None


@pytest.mark.asyncio
async def test_the_dispatcher_rereads_armed_per_action() -> None:
    live = armed_state()
    lines: list[str] = []
    s = session_with(live, lines)
    s.begin_turn(TABLE, SHOWN, language="en")
    steady(s, TABLE)  # F051: the step observe sees the same screen
    first = await s.submit(action(Verb.TAP, "e1", app=NOTES, n=1))
    live.end()  # disarmed mid-turn (a stop would also cancel the turn)
    second = await s.submit(action(Verb.TAP, "e1", app=NOTES, n=2))
    assert first.event == "ready" and first.act is not None  # armed: ticketed (and still not sent)
    assert second.event == "held" and second.act is None
