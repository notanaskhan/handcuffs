"""F183 (F138 security review (a)): the must-approve judge accepts only the exact line `y⏎` or `Y⏎`."""

import pytest

from hc.session.confirm_types import Approved, Cancelled, CancelReason, NoAnswer, judge
from unit.session.support import request

APPROVE = [b"y\n", b"Y\n"]
DECLINE = [b"n\n", b"N\n"]
OTHER_INPUT = [b"y", b"Y", b"y\r\n", b"y\r", b" y\n", b"y \n", b"Y \n", b"yes\n", b"yy\n", b"\x1by\n", b"n",
               b"\n", b"", b"y\n\n", b"\ty\n", NoAnswer.EOF, NoAnswer.TOO_LONG, NoAnswer.EARLY]  # fmt: skip


@pytest.mark.parametrize("answer", APPROVE)
def test_only_the_exact_lines_approve(answer: bytes) -> None:
    assert type(judge(request(1), answer)) is Approved


@pytest.mark.parametrize("answer", DECLINE)
def test_n_line_declines(answer: bytes) -> None:
    assert judge(request(1), answer) == Cancelled(CancelReason.DECLINED)


@pytest.mark.parametrize("answer", OTHER_INPUT)
def test_everything_else_is_other_input(answer: object) -> None:
    assert judge(request(1), answer) == Cancelled(CancelReason.OTHER_INPUT)


@pytest.mark.parametrize("answer", [NoAnswer.UNAVAILABLE, "y\n", None, 1])
def test_no_terminal_or_not_bytes_is_other(answer: object) -> None:
    assert judge(request(1), answer) == Cancelled(CancelReason.OTHER)
