"""F044: TerminalPrompter heads-up countdown on a pseudo-terminal (os.openpty, offline; rev 2 items 4-5).

Canonical mode only: an answer counts once Enter is pressed. A line entered during the dwell cancels; a
partial line typed during the dwell is flushed, and its later Enter arrives as an empty line, which cancels.
"""

import asyncio
import os
import termios
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

import hc.session.confirm_terminal as confirm_terminal
from hc.safety.tiers import Proceed
from hc.session.confirm import (
    COUNTDOWN_S,
    Cancelled,
    CancelReason,
    ConfirmQueue,
    ConfirmResult,
    HeadsUpApproved,
)
from hc.session.confirm_render import HEADS_UP_NOTICES, HEADS_UP_PROMPT
from hc.session.confirm_terminal import DWELL_S, TerminalPrompter
from unit.session.pty_support import Pty, close_pty, open_pty
from unit.session.support import heads_up, settle, wait_until

pytestmark = pytest.mark.asyncio
EXPIRY = HeadsUpApproved(action_id="act_1", decision_id="dec_1", by=Proceed.EXPIRY)
NOW = HeadsUpApproved(action_id="act_1", decision_id="dec_1", by=Proceed.NOW)
OTHER = Cancelled(CancelReason.OTHER)


@pytest_asyncio.fixture
async def pty() -> AsyncIterator[Pty]:
    p = open_pty()
    p.set_mode(icrnl=True)  # a real terminal's default: canonical, CR becomes NL
    try:
        yield p
    finally:
        leaks = close_pty(p)
    assert leaks == []


def start(p: Pty, prompter: TerminalPrompter | None = None) -> asyncio.Task[ConfirmResult]:
    queue = ConfirmQueue(prompter or p.prompter(), clock=p.clock)
    return asyncio.create_task(queue.submit(heads_up()))


async def on_screen(p: Pty) -> None:
    """The card is written, shown() was called: the dwell and the countdown are both running."""
    start_at = p.clock.now

    def running() -> bool:  # exactly the dwell and the countdown: shown() was called and the queue saw it
        deadlines = sorted(round(d - start_at, 6) for d, _ in p.clock._sleepers)
        return deadlines == [DWELL_S, COUNTDOWN_S]

    await wait_until(lambda: p.text().count(HEADS_UP_PROMPT) == 1 and running())


async def past_dwell(p: Pty) -> None:
    p.clock.advance(DWELL_S - p.clock.now)
    await wait_until(lambda: p.clock.sleepers <= 1)  # the countdown is left (reading), or the prompt ended


async def run_out(p: Pty) -> None:
    """Let the whole countdown pass in ordinary steps (never one big jump, which cancels on its own)."""
    for t in (DWELL_S, 1.0, 2.0, COUNTDOWN_S):
        await asyncio.sleep(0.05)
        p.clock.advance(t - p.clock.now)
    await asyncio.sleep(0.05)


async def typed(p: Pty, data: bytes) -> None:
    p.type(data)
    await asyncio.sleep(0.02)  # let the terminal take it


async def test_silence_proceeds_at_expiry(pty: Pty) -> None:
    task = start(pty)
    await on_screen(pty)
    await past_dwell(pty)
    pty.clock.advance(COUNTDOWN_S - 0.01 - pty.clock.now)
    await settle()
    assert not task.done()
    pty.clock.advance(0.01)
    assert await asyncio.wait_for(task, 2) == EXPIRY
    await wait_until(lambda: HEADS_UP_NOTICES[Proceed.EXPIRY] in pty.text())


async def test_y_enter_after_the_dwell_goes_ahead_now(pty: Pty) -> None:
    task = start(pty)
    await on_screen(pty)
    await past_dwell(pty)
    pty.type(b"y\n")
    assert await asyncio.wait_for(task, 2) == NOW


async def test_enter_after_the_dwell_cancels(pty: Pty) -> None:
    task = start(pty)
    await on_screen(pty)
    await past_dwell(pty)
    pty.type(b"\n")
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.DECLINED)


async def test_a_line_typed_before_the_card_is_flushed(pty: Pty) -> None:
    await typed(pty, b"\n")  # neither cancels nor goes ahead: it predates the card
    task = start(pty)
    await on_screen(pty)
    await past_dwell(pty)
    pty.clock.advance(COUNTDOWN_S - pty.clock.now)
    assert await asyncio.wait_for(task, 2) == EXPIRY


@pytest.mark.parametrize("line", [b"y\n", b"\n", b"n\n"])
async def test_a_line_entered_during_the_dwell_cancels(pty: Pty, line: bytes) -> None:
    task = start(pty)
    await on_screen(pty)
    await typed(pty, line)
    await past_dwell(pty)
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.OTHER_INPUT)
    pty.clock.advance(10)
    await settle()
    assert task.result() == Cancelled(CancelReason.OTHER_INPUT)


async def test_y_in_the_dwell_and_enter_after_it_cancels(pty: Pty) -> None:
    task = start(pty)
    await on_screen(pty)
    pty.clock.advance(0.2)
    await typed(pty, b"y")  # t=0.2, no Enter yet
    await past_dwell(pty)  # t=0.4: the partial line is flushed
    pty.clock.advance(0.2)  # t=0.6
    pty.type(b"\n")  # arrives as an empty line: Cancel
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.DECLINED)


async def test_residual_unterminated_dwell_input_is_lost(pty: Pty) -> None:
    """Documented residual (rev 2 item 4 amendment): a half-typed `y` with no Enter, pending when the dwell
    ends, is flushed; with silence after it, the heads-up goes ahead at expiry. The card says Enter is needed.
    """
    task = start(pty)
    await on_screen(pty)
    await typed(pty, b"y")
    await past_dwell(pty)
    pty.clock.advance(COUNTDOWN_S - pty.clock.now)
    assert await asyncio.wait_for(task, 2) == EXPIRY


async def test_terminal_leaves_the_foreground_before_expiry_cancels(pty: Pty) -> None:
    clock = pty.clock
    task = start(pty, pty.prompter(foreground=lambda fd: clock.now < 1.0))
    await on_screen(pty)
    await past_dwell(pty)
    clock.advance(COUNTDOWN_S - clock.now)
    assert await asyncio.wait_for(task, 2) == OTHER


async def test_not_the_foreground_never_proceeds(pty: Pty) -> None:
    task = start(pty, pty.prompter(foreground=lambda fd: False))
    await settle()
    pty.clock.advance(10)
    assert await asyncio.wait_for(task, 2) == OTHER
    assert HEADS_UP_PROMPT not in pty.text()


async def test_stdin_not_the_terminal_never_proceeds(pty: Pty) -> None:
    import os

    read, write = os.pipe()
    try:
        prompter = TerminalPrompter(
            clock=pty.clock, opener=pty.opener, stdin_fd=read, foreground=lambda fd: True
        )
        task = start(pty, prompter)
        await settle()
        pty.clock.advance(10)
        assert await asyncio.wait_for(task, 2) == OTHER
    finally:
        os.close(read)
        os.close(write)


async def test_no_dev_tty_never_proceeds(pty: Pty) -> None:
    def missing() -> int:
        raise OSError("no tty")

    prompter = TerminalPrompter(
        clock=pty.clock, opener=missing, stdin_fd=pty.slave, foreground=lambda fd: True
    )
    task = start(pty, prompter)
    await settle()
    pty.clock.advance(10)
    assert await asyncio.wait_for(task, 2) == OTHER


async def test_shown_comes_only_after_the_whole_card_is_written(pty: Pty) -> None:
    text = "\n".join(f"line {i:05d}" for i in range(5000))  # ~55 KB: the write must wait for room
    queue = ConfirmQueue(pty.prompter(), clock=pty.clock)
    task = asyncio.create_task(queue.submit(heads_up(text=text)))
    await on_screen(pty)
    assert pty.text().count("│ line ") == 5000  # all of it was on screen before the countdown started
    await past_dwell(pty)
    pty.type(b"y\n")
    assert await asyncio.wait_for(task, 2) == NOW


# --- security review MEDIUM 1: no newline must never mean "no cancel" ---------------------------------------


async def test_raw_mode_n_cr_cancels(pty: Pty) -> None:
    pty.set_mode(canonical=False, icrnl=True)
    task = start(pty)
    await asyncio.sleep(0.05)
    await typed(pty, b"n\r")
    await run_out(pty)
    assert await asyncio.wait_for(task, 2) == OTHER


async def test_no_icrnl_cr_cancels(pty: Pty) -> None:
    pty.set_mode(canonical=True, icrnl=False)
    task = start(pty)
    await asyncio.sleep(0.05)
    await typed(pty, b"\r")
    await run_out(pty)
    assert await asyncio.wait_for(task, 2) == OTHER


async def test_canonical_n_then_ctrl_d_cancels(pty: Pty) -> None:
    task = start(pty)
    await on_screen(pty)
    await past_dwell(pty)
    pty.type(b"n\x04")  # VEOF hands over `n` with no newline
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.OTHER_INPUT)


async def test_terminal_switched_to_raw_during_the_countdown_cancels_at_expiry(pty: Pty) -> None:
    task = start(pty)
    await on_screen(pty)
    await past_dwell(pty)
    pty.set_mode(canonical=False, icrnl=True)
    pty.clock.advance(COUNTDOWN_S - pty.clock.now)
    assert await asyncio.wait_for(task, 2) == OTHER


# --- security review MEDIUM 2: output paused with XOFF -----------------------------------------------------


async def test_output_paused_by_xoff_never_goes_ahead(pty: Pty) -> None:
    attrs = termios.tcgetattr(pty.slave)
    assert attrs[0] & termios.IXON
    await typed(pty, b"\x13")  # XOFF: the card sits in the output queue, never on screen
    task = start(pty)
    await asyncio.sleep(0.1)
    assert HEADS_UP_PROMPT not in pty.text()
    await run_out(pty)
    assert await asyncio.wait_for(task, 2) == OTHER
    os.write(pty.master, b"\x11")  # XON, so the pty closes cleanly


async def test_countdown_starts_only_once_paused_output_drains(pty: Pty) -> None:
    """XOFF before the card, XON at t=1.0: the countdown starts at 1.0 (when the card left the output queue),
    so the heads-up is still pending at 3.99 and goes ahead at 4.0, not at 3.0."""
    clock = pty.clock
    await typed(pty, b"\x13")  # XOFF
    task = start(pty)
    await asyncio.sleep(0.1)
    assert HEADS_UP_PROMPT not in pty.text() and not task.done()
    clock.advance(1.0)
    await asyncio.sleep(0.05)
    assert not task.done()
    os.write(pty.master, b"\x11")  # XON at t=1.0: the card drains

    def countdown_from_1() -> bool:
        return sorted(round(d, 6) for d, _ in clock._sleepers) == [1.0 + DWELL_S, 1.0 + COUNTDOWN_S]

    await wait_until(lambda: HEADS_UP_PROMPT in pty.text() and countdown_from_1())
    for t in (1.0 + DWELL_S, 2.0, 3.0, 3.99):
        clock.advance(t - clock.now)
        await asyncio.sleep(0.05)
    assert not task.done()  # a countdown started at t=0 would have gone ahead at 3.0
    clock.advance(4.0 - clock.now)
    assert await asyncio.wait_for(task, 2) == EXPIRY


# --- security review LOW: a line arriving between the FIONREAD check and the flush -------------------------


async def test_a_line_arriving_around_the_flush_cancels(pty: Pty, monkeypatch: pytest.MonkeyPatch) -> None:
    real = confirm_terminal._flush_input

    def flush_then_line(fd: int) -> None:
        real(fd)
        os.write(pty.master, b"y\n")  # typed just after the flush

    monkeypatch.setattr(confirm_terminal, "_flush_input", flush_then_line)
    task = start(pty)
    await on_screen(pty)
    await past_dwell(pty)
    assert await asyncio.wait_for(task, 2) == Cancelled(CancelReason.OTHER_INPUT)
