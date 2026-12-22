"""Taps the client's AX press can't serve (pointer-click, ADR 0071; human 2026-12-23, live 02:35: "open
YouTube in Chrome and search for lo-fi music": `tap` "YouTube" failed `unsupported` four times, re-planned
each time).

Most web and Electron elements (clickable divs, images, tiles, custom components) have no usable AXPress. The
client then clicks them with the real pointer (HCClient.PointerClick): same act, same ticket, same gate
decision. The pointer can only click the app in front, so:
- `wants_front`: in armed Live a tap whose target the client's press won't serve (a role outside
  CLIENT_PRESS_ROLES and EDITABLE_ROLES, never a secure row or one of NEVER_ROLES) or whose target already
  failed `unsupported` while the app may not have been in front, first brings its app forward through
  hc.session.input_front (the same gated rebring keys use, with its own cap and every one of its "never"s);
- `failed`: a tap that came back `failed/unsupported` with the app held in front (the pointer could not run
  either) marks its target unclickable for the task; without a hold it marks the target for a bring first;
- `blocked`: an identical tap on an unclickable target is never dispatched again this task; the turn re-plans
  with UNCLICKABLE_NOTE (fixed wording, no screen text) instead.
Nothing here decides what the gate allows: it only skips a step or asks for the app in front.
"""

from typing import Any, Final

from hc.core.action import Action, Verb
from hc.safety.gate import Mode
from hc.safety.intent import EDITABLE_ROLES, SECURE_ROLES
from hc.session.outcome import Cause, Effect, Kind, StepOutcome
from hc.session.replan import Retry, Why

# The roles the client's AX click ladder (HCClient.ClickLadder) serves without the app in front: presses,
# row/cell selection, and pop-up/menu buttons and items. Anything else may need the pointer.
CLIENT_PRESS_ROLES: Final = frozenset({
    "AXButton", "AXCheckBox", "AXRadioButton", "AXLink", "AXDisclosureTriangle", "AXRow", "AXCell",
    "AXPopUpButton", "AXMenuButton", "AXMenuItem",
})  # fmt: skip
# HCClient.PointerClick.neverRoles: never clicked by pointer, so never brought forward for it.
NEVER_ROLES: Final = frozenset({
    "AXWindow", "AXApplication", "AXSheet", "AXDrawer", "AXWebArea", "AXScrollArea", "AXSplitGroup",
    "AXMenuBar", "AXScrollBar", "AXSlider", "AXIncrementor", "AXValueIndicator", "AXSplitter",
    "AXSecureTextField", "AXLayoutArea", "AXBrowser", "AXList", "AXTable", "AXOutline", "AXGrid", "AXToolbar",
    "AXTabGroup", "AXRadioGroup",
})  # fmt: skip
UNCLICKABLE_NOTE: Final = (
    "That element can't be clicked here: tapping it again will not work. Try another way: a keyboard "
    "shortcut, a different element, or searching instead."
)


def _fingerprint(session: Any, action: object) -> str | None:
    if not isinstance(action, Action) or action.verb is not Verb.TAP or action.target is None:
        return None
    try:
        return str(session.resolver.fingerprint(action.target))
    except Exception:
        return None


def wants_front(session: Any, action: object) -> bool:
    """A tap the client can only do with the pointer (so with its app in front); see the module doc."""
    fingerprint = _fingerprint(session, action)
    if fingerprint is None or session.ctx.mode is not Mode.LIVE or fingerprint in session.focus.unclickable:
        return False
    assert isinstance(action, Action) and action.target is not None  # _fingerprint checked both
    try:
        info = session.resolver.resolve(action.target)
    except Exception:
        return False
    if info is None or info.secure or info.role in SECURE_ROLES or info.role in NEVER_ROLES:
        return False
    if fingerprint in session.focus.needs_front:
        return True
    return info.role not in CLIENT_PRESS_ROLES and info.role not in EDITABLE_ROLES


def failed(session: Any, action: object, status: object, reason: object) -> bool:
    """After a tap's result: True when its target is now unclickable for the task (the caller notes it)."""
    fingerprint = _fingerprint(session, action)
    if fingerprint is None or status != "failed" or reason != "unsupported":
        return False
    focus = session.focus
    if focus.hold is not None or fingerprint in focus.needs_front:
        focus.unclickable.add(fingerprint)
        return True
    focus.needs_front.add(fingerprint)  # the next tap on it brings the app forward first
    return False


def blocked(session: Any, action: object) -> bool:
    """An identical tap on a target that already proved unclickable this task: never dispatched again."""
    fingerprint = _fingerprint(session, action)
    return fingerprint is not None and fingerprint in session.focus.unclickable


def blocked_retry(session: Any, action: object, step: int) -> Retry | None:
    """`blocked` as the turn's stop: a re-plan with the failed-unsupported note and UNCLICKABLE_NOTE (nothing
    was sent; it counts as a failure of the step, so F067's retry cap still pauses a loop)."""
    if not blocked(session, action):
        return None
    outcome = StepOutcome(Kind.FAILED, Cause.UNSUPPORTED, Effect.NONE)
    return Retry(step, Why.FAILED, outcome, hint=UNCLICKABLE_NOTE)
