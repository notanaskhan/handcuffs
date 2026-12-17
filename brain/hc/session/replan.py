"""F050 re-plan after a `stale` step (docs/sprints/F050.md § 1 G4, Rev 2 § 11.4; ADR 0038).

A step is stale when the client's `act_result` is `refused/stale` or the step check found the judged target's
fingerprint gone or twinned (`deny.stale_target`). `run_turn` then drops the rest of the turn and plans again
from a fresh observation, at most `MAX_STALE_REPLANS` times per run. The new planner turn gets one fixed note:
integers only, never labels, refs, values or anything the client or the model wrote.

- `n`: the 1-based index of the stopped action among the turn's submitted actions with an input verb
  (tap put keys scroll pick launch; say, ask, wait, look, find, done and fail don't count);
- `m`: acts with result `verified` so far in this run, across every planner turn.
"""

from dataclasses import dataclass

from hc.session.run_text import MAX_STALE_REPLANS

__all__ = ["MAX_STALE_REPLANS", "Progress", "Stale", "note"]


@dataclass(frozen=True, slots=True)
class Stale:
    """A turn that ended on a stale step (n as above)."""

    step: int


@dataclass(slots=True)
class Progress:
    """Counts across one `hc run`: verified acts (m) and re-plans so far."""

    verified: int = 0
    replans: int = 0


def note(step: int, done: int) -> str:
    if type(step) is not int or type(done) is not int or step < 1 or done < 0:
        raise ValueError("the re-plan note takes two non-negative integers")
    return (
        f"Your previous plan stopped before its step {step} because the screen changed. {done} step(s) "
        "of this task are done so far; the screen below shows the result. Plan only what is left."
    )
