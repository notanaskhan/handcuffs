"""vision-speed (ADR 0077): `task_done`, the reply's own "this finishes it" (hc.providers.cu_tools).

Live, every 1-2 step task spent one more model turn (~0.9-1.4 s) plus a settle screenshot (1.3-3.3 s) only for
the model to say "done". A reply may now end with `task_done {summary}` after its actions. It posts nothing
and is never gated (it is not an action: like a reply with no tool calls, it only ends the task).

- Honoured only as the batch's last call, only in a looping (Live) task, and only when every earlier call of
  the batch ran (no error, no halt, no pause, no stop, no cap). Then the task ends `done` with the summary;
  no settle screenshot is taken and no further model call is made.
- Otherwise it is answered with a fixed error and the loop goes on as before (the model sees the results).
- A `task_done` anywhere but last is answered with a fixed error (the batch halts there, like any failure).
"""

from typing import Any

from hc.core.printable import safe_text
from hc.providers.computer_use import CuResult

NAME = "task_done"
SUMMARY_MAX = 200
NOT_DONE = "Not finished: an action before task_done didn't complete. Look at the results and go on."
NOT_LAST = "Error: task_done must be the last call of a reply."
MORE = "Not finished: the user added to the task (below). Go on with it."  # task-stream


def is_finish(call: dict[str, Any]) -> bool:
    return call.get("name") == NAME and call.get("toolset_name") is None


def split(calls: tuple[dict[str, Any], ...]) -> tuple[tuple[dict[str, Any], ...], dict[str, Any] | None]:
    """(the calls to run, the trailing task_done or None)."""
    if calls and is_finish(calls[-1]):
        return calls[:-1], calls[-1]
    return calls, None


def summary(call: dict[str, Any], fallback: str) -> str | None:
    """The user-facing sentence: the call's summary, else the reply's text; bounded, printable."""
    data = call.get("input")
    said = data.get("summary") if isinstance(data, dict) else None
    text = said if isinstance(said, str) and said.strip() else fallback
    text = text.strip() if isinstance(text, str) else ""
    return safe_text(text, SUMMARY_MAX) if text else None


def honoured(results: list[CuResult]) -> bool:
    """Every earlier call of the batch ran without an error."""
    return all(not r.is_error for r in results)


def refused(call: dict[str, Any], text: str = NOT_DONE) -> CuResult:
    return CuResult(str(call.get("id", "")), None, text=text, is_error=True)
