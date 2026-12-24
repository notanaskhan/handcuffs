"""Human 2026-12-25: "all sends should go through, I want to implement the never ask rule until specified
otherwise". routing.toml `[planner] sends = "never_ask"` gives the session's gate the shipped confirm rules
with the send flip on (hc.safety.stages: every send reading runs with `note:always_confirm.send`; the strict
send floors still ask: a Return in a terminal, control characters, the structural search floor). The vision
path still holds each send 3 s ("Sending in 3s, say cancel", hc.cu.send_hold). The default ("ask") keeps the
shipped rules as they are.
"""

import dataclasses

from hc.safety.confirm_rules import ConfirmRules, default_rules


def send_rules(never_ask: bool) -> ConfirmRules | None:
    """The rules for this session's gate; None: the shipped rules."""
    if not never_ask:
        return None
    return dataclasses.replace(default_rules(), send_taps=False)


__all__ = ["send_rules"]
