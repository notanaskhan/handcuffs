"""Release 2 item 2 (general agent § 6): act on the opening clause of a request while the user is still
speaking ("open YouTube and search for lo-fi and play the first one": YouTube opens on the stable partial,
the search and the play run on the final transcript).

hc.session.early_plan starts this when the partial's head is a closed opening clause (hc.engine.opening:
"open <name>" followed by "and" / "then" / a comma and more words) that has stayed the same for the settle
time, and the partial passes `act_ok` (the security pass's guard: at least 3 words, no hold or stop word,
Housefly not speaking). It runs in hc.cu.prewarm's slot, keyed on the clause, so the growing partial keeps it.

1. Quick (no model call): one opening step built here, never by a model: the name as a host (`github.com`)
   -> `open_url` to its front page; any other name -> `launch` by that name, which the gate resolves against
   the installed apps by exact name only (hc.safety.launch_resolve) and denies otherwise. It goes through
   the early actor like any early step (hc.cu.early_act: gate, plain allow only, ticket, client).
2. Nothing posted (no such app, no browser in front): the clause alone goes to the planner as an early
   opening (hc.cu.prewarm `_open` on the clause text), whose reply runs only when it is opening steps only
   (hc.cu.early_gate).

The final's task never adopts this opening's history (its words differ): it starts from a fresh screenshot
with `Early.note()` saying what already ran, so the planner goes on from there and doesn't open it twice.
"""

import json
import time
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urlunsplit

from hc.cu import early_act, early_gate
from hc.cu.calls import State, capture
from hc.engine import opening
from hc.providers.computer_use import CuResult

NOTE_HEAD: Final = ("While the user was still speaking, these opening steps already ran (the screenshot "
                    "shows the screen now). Don't repeat them; go on with the rest of the task:")  # fmt: skip
INPUT_MAX: Final = 160


@dataclass
class Early:
    """What ran early for a clause: the early state, the run, the clause and when its partial was stable."""

    clause: str
    state: State
    ran: early_act.EarlyRan
    batch: tuple[dict[str, Any], ...]
    stable_at: float  # monotonic seconds: the clause's settle timer fired

    def note(self) -> str:
        lines = [NOTE_HEAD]
        for call, got in zip(self.batch, self.ran.results, strict=False):
            said = json.dumps(call.get("input", {}), ensure_ascii=True, sort_keys=True)[:INPUT_MAX]
            lines.append(f"- {call.get('name')} {said}: {_result(got)}")
        return "\n".join(lines)

    def partial_ms(self) -> int:
        """Stable partial -> the first early action done (0 when none was)."""
        first = self.ran.first_at
        return max(1, int((first - self.stable_at) * 1000)) if first is not None else 0


def rest(task: str) -> str:
    """The final's words after its opening clause (the part still to do), or the whole task."""
    got = opening.lead(task)
    return got.rest if got is not None and got.rest else task


def _result(got: CuResult) -> str:
    if got.is_error:
        return "not done"
    return "done"


def quick_batch(name: str, site: str | None) -> tuple[dict[str, Any], ...] | None:
    """The one opening step for a clause, or None. Built here from the user's words, never by a model."""
    if site is not None:
        call = {"type": "tool_use", "id": "early_open_1", "name": "open_url",
                "input": {"url": urlunsplit(("https", site, "/", "", ""))}}  # fmt: skip
    else:
        call = {"type": "tool_use", "id": "early_open_1", "name": "launch", "input": {"app": name}}
    return early_gate.opening_batch((call,))


async def run(clause: str, name: str, site: str | None, client: Any, act: Any, phase: early_act.Cancel,
              stable_at: float | None = None) -> Early | None:  # fmt: skip
    """The quick opening step on a fresh look; None when nothing was posted (the caller asks the planner)."""
    stable_at = time.monotonic() if stable_at is None else stable_at
    batch = quick_batch(name, site)
    if batch is None or act is None or phase.cancelled:
        return None
    state = State()
    shot, _ = await capture(client, state)
    if shot is None or phase.cancelled:
        return None
    phase.acting = True
    try:
        ran = await act(state, client, batch, phase)
    finally:
        phase.acting = False
    if ran is None:
        return None
    return Early(clause=clause, state=state, ran=ran, batch=batch, stable_at=stable_at)
