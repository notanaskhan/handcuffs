"""F183 Rev 2 R4: the run's OutputHold keeps every line, in order, while a card is up; nothing is dropped."""

import io
import json

import pytest

from hc.cli.out_hold import OutputHold as _Hold


def write(stream: io.StringIO, line: str) -> None:
    stream.write(line + "\n")


def OutputHold() -> _Hold:  # the run's writer, as run_cmd passes it
    return _Hold(write)


class Tee(io.StringIO):
    def __init__(self, name: str, merged: list[str]) -> None:
        super().__init__()
        self.tag, self.merged = name, merged

    def write(self, s: str) -> int:
        self.merged.append(f"{self.tag}:{s}")
        return super().write(s)


def test_lines_pass_through_when_not_held() -> None:
    out, err = io.StringIO(), io.StringIO()
    hold = OutputHold()
    hold.line(out, "a")
    hold.line(err, "b")
    assert (out.getvalue(), err.getvalue()) == ("a\n", "b\n")


def test_held_lines_come_out_once_in_order_across_streams() -> None:
    merged: list[str] = []
    o, e = Tee("out", merged), Tee("err", merged)
    hold = OutputHold()
    hold.hold()
    hold.line(o, "1")
    hold.line(e, "2")
    hold.line(o, "3")
    assert merged == [] and hold.held
    hold.release()
    assert merged == ["out:1\n", "err:2\n", "out:3\n"] and not hold.held
    hold.release()  # idempotent: nothing twice
    assert len(merged) == 3


def test_no_loss_after_many_lines() -> None:
    out = io.StringIO()
    hold = OutputHold()
    hold.hold()
    for n in range(1000):
        hold.line(out, f"line {n}")
    stop = json.dumps({"event": "cancelled_by_stop", "kind": "confirmation"})
    hold.line(out, stop)
    hold.line(
        out, "[cli · Notes] declined: you said no; nothing was done and the rest of this task was dropped."
    )
    hold.line(out, "denied: deny.stopped  (not sent)")
    assert out.getvalue() == ""
    hold.release()
    shown = out.getvalue().splitlines()
    assert len(shown) == 1003 and shown[:1000] == [f"line {n}" for n in range(1000)]
    assert shown[1000] == stop and "declined:" in shown[1001] and shown[1002].startswith("denied:")


def test_release_in_finally_after_an_error() -> None:
    out = io.StringIO()
    hold = OutputHold()
    with pytest.raises(RuntimeError):
        hold.hold()
        try:
            hold.line(out, "kept")
            raise RuntimeError
        finally:
            hold.release()
    assert out.getvalue() == "kept\n" and not hold.held
