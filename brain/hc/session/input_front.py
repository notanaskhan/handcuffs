"""Keys go to the app in front (interact, human 2026-12-22; live 23:16, "open youtube and search for lo fi
music": the client refused Chrome's `keys` twice while the human was speaking from another app).

A keystroke (a combo, Return, Escape, Tab) reaches whichever app the keyboard belongs to, so before a `keys`
action in armed Live the target app is put in front through the existing gated bring-forward: the same
`rebring` the confirm card uses (bring_forward.rebring through `Session.submit`: the gate's focus-change
stage, its own ticket and disclosure; the client fixes an app already in front in place, ADR 0070) and held
until the turn's end, when home comes back (session_focus.release). Only then does the keys action take its
own fresh step check and decision. AX-only acts (tap through AXPress, put through AX set/insert) never ask for
this: they work with the app in the background. pointer-click (ADR 0071): a tap the client can only do with
the real pointer (hc.session.tap_fallback.wants_front) is brought forward the same way, under the same cap.

Never: in Rehearsal or an unarmed Live (nothing is posted), for another agent or another app, while a hold is
already up, after the user moved away from a hold (`left_alone/user_moved`: never fight the user), past
MAX_INPUT_BRINGS per task, or when the run wired no bring hook. A bring that fails prints its own line and the
keys action goes on to the client's own checks (which refuse it if the app still isn't in front).
"""

from typing import Any, Final

from hc.core.action import Action, Verb
from hc.safety.gate import Mode
from hc.session import tap_fallback

MAX_INPUT_BRINGS: Final = 6  # per task: each turn's end gives home back, so a long task may need a few


def wants(session: Any, action: object) -> bool:
    """A `keys` action (pointer-click: or a tap only the pointer can do) of the session's own agent in its own
    app, in armed Live, with no hold up."""
    if not isinstance(action, Action) or session.stopped:
        return False
    if action.verb is not Verb.KEYS and not tap_fallback.wants_front(session, action):
        return False
    focus = session.focus
    if action.agent != session.agent or action.app.bundle_id != session.target.bundle_id:
        return False
    if session.ctx.mode is not Mode.LIVE or session.turn_pid is None or focus.hold is not None:
        return False
    if focus.input_brings >= MAX_INPUT_BRINGS or focus.last_back == ("left_alone", "user_moved"):
        return False
    return focus.has_rebring() is True


async def bring(session: Any, action: object, *, armed: bool) -> None:
    """Put the target app in front for a keys action (see the module doc); never raises, never refuses."""
    if not armed or not wants(session, action):
        return
    focus, barrier = session.focus, session.barrier
    focus.input_brings += 1
    waited = barrier.waited  # the bring is the agent's own focus move, not the re-check after a card
    barrier.waited = False
    focus.for_input = True
    try:
        await focus.rebring_now()
    except Exception:
        return
    finally:
        focus.for_input = False
        barrier.waited = barrier.waited or waited
