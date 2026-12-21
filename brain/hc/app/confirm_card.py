"""The confirmation pop-up's brain → app lines (F153, app channel 1.4, ADR 0053).

`card_show` turns one ConfirmRequest into one canonical `confirm_show` line:
- trusted fields come from brain code only, never from screen or model text: `action` is the request's
  ActionLine rendering (strict ASCII, F138), `why` the rule ids with their fixed WHY texts (at most WHY_CAP,
  the rest counted in `more_why`), `launch` the gate's own resolved bundle id (pattern-checked, F138 (b)),
  `agent.id`, `app.bundle_id`, the tier, `limit_ms` (from the constants only), `lines` / `chars` (counted
  from the raw text) and `waiting`;
- untrusted fields (agent and app names, the target label, the text) are escaped here with the terminal card's
  own escaping (confirm_render.escape_field / escape_text): after it only printable characters remain, plus
  `\\n` in `text`. The app re-checks and refuses a card that still carries a control, format or bidi
  character.
A card too large to review (confirm_render.too_large) or whose encoded line exceeds the channel's MAX_LINE is
never sent: None, and the queue cancels it.

`card_close` tells the app a card is over (display only: the brain already judged it).
"""

import re
from typing import Any, Final, Literal

from hc.app.channel import BUNDLE, MAX_LINE, TASK_ID, encode_line
from hc.app.confirm_messages import CARD_ID
from hc.safety.tiers import Tier
from hc.session.confirm_render import WHY_CAP, escape_field, escape_text, too_large
from hc.session.confirm_types import COUNTDOWN_S, TIMEOUT_S, ConfirmRequest

CloseReason = Literal["approved", "now", "expiry", "declined", "timeout", "cancelled", "stopped", "replaced"]
CLOSE_REASONS: Final = (
    "approved",
    "now",
    "expiry",
    "declined",
    "timeout",
    "cancelled",
    "stopped",
    "replaced",
)
WAITING_MAX: Final = 99
_LAUNCH = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")  # reverse-DNS, folded (the gate casefolds bundle ids)


def limit_ms(tier: Tier) -> int:
    """From the constants only: no config or model output changes it."""
    return int(COUNTDOWN_S * 1000) if tier is Tier.HEADS_UP else int(TIMEOUT_S * 1000)


def _lines(text: str) -> int:
    return text.count("\n") + 1


def card_body(
    request: ConfirmRequest, *, card: str, task: str, waiting: int, launch: str | None
) -> dict[str, Any]:
    if CARD_ID.fullmatch(card) is None or TASK_ID.fullmatch(task) is None:
        raise ValueError("card or task id is malformed")
    if launch is not None and _LAUNCH.fullmatch(launch) is None:
        launch = None  # never shown unless it is a plain reverse-DNS id
    if BUNDLE.fullmatch(request.app.bundle_id) is None:
        raise ValueError("the app's bundle id is malformed")
    why = request.why
    shown = why[:WHY_CAP]
    return {
        "card": card,
        "task": task,
        "action_id": str(request.action_id),
        "decision_id": request.decision_id,
        "tier": "heads_up" if request.tier is Tier.HEADS_UP else "must",
        "limit_ms": limit_ms(request.tier),
        "action": request.action_line.render(),
        "why": [{"rule_id": w.rule_id, "text": w.text} for w in shown],
        "more_why": min(len(why) - len(shown), WAITING_MAX),
        "launch": launch,
        "agent": {"id": str(request.agent.id), "name": escape_field(request.agent.name)},
        "app": {"bundle_id": request.app.bundle_id, "name": escape_field(request.app.name)},
        "target": escape_field(request.target_label),
        "text": escape_text(request.text),
        "lines": _lines(request.text),
        "chars": len(request.text),
        "waiting": max(0, min(waiting, WAITING_MAX)),
    }


def card_show(
    request: ConfirmRequest, *, card: str, task: str, waiting: int, launch: str | None
) -> bytes | None:
    """One canonical `confirm_show` line, or None when the card is too large to review or to send."""
    if too_large(request):
        return None
    line = encode_line(
        "confirm_show", card_body(request, card=card, task=task, waiting=waiting, launch=launch)
    )
    if len(line) - 1 > MAX_LINE:
        return None
    return line


def card_close(card: str, reason: CloseReason) -> bytes:
    if CARD_ID.fullmatch(card) is None or reason not in CLOSE_REASONS:
        raise ValueError("invalid confirm_close")
    return encode_line("confirm_close", {"card": card, "reason": reason})
