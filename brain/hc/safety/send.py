"""Send presses are one send tap in every language (F188 security fix H1, spec S-4, ADR 0055 § 3; human
decision 2026-12-21: a send asks once in every language and never just runs). Single purpose: read whether a
pressed control sends.

- `send_press(target, item)`: the control's name (hc.safety.pressed.name_fields: label, picked item, and near
  text when those don't name it) holds a send word in any language (hc.safety.send_words), or the label is a
  send icon's SF Symbol name ("paperplane.fill"). Values are not read: a value never names a send.
- `check(action, ctx)`: `("send:press",)` when the action presses such a control (hc.safety.pressed: tap,
  pick, space or Return on a non-editable focus, put into a non-editable target), in every UI language and
  label profile; AlwaysConfirmStage adds `always_confirm.send`. `("send:unreadable",)` when the read fails or
  the reading raises: the stage adds `name_floor.unknown` (one id, shared with spend's own unreadable read).
  One-way invariant (tested): every `send:press` with Sends on is a `label.sends` or `label.unknown` deny with
  Sends off (the label stage reads `send_press` too).
"""

from typing import Any

from hc.core.action import Action
from hc.safety.intent import TargetInfo
from hc.safety.pressed import name_fields, pressed
from hc.safety.send_words import send_word

PRESS, UNREADABLE = "send:press", "send:unreadable"


def send_press(target: TargetInfo, item: str = "") -> bool:
    return send_word(name_fields(target, item))


def check(action: Action, ctx: Any) -> tuple[str, ...]:
    try:
        target, item, ok = pressed(action, ctx.resolver)
        if not ok:
            return (UNREADABLE,)
        return (PRESS,) if target is not None and send_press(target, item) else ()
    except Exception:
        return (UNREADABLE,)


__all__ = ["PRESS", "UNREADABLE", "check", "send_press"]
