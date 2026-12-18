"""Where the character cursor goes for an act (F069, docs/sprints/F069.md § 3.2, Rev 2 R2.13; ADR 0049).

`Session._deliver`, the one choke point every action path reaches after the dispatcher (planner, confirm
yes, confirm now, bring-forward), attaches the point here: (a) the target row's frame centre from the shown
table the gate judged; (b) for an act at focus (no target), the focused row's; else None, and the sender
falls back to the agent's last point (c) or sends nothing (d). The point is never a gate input and never in
the ticket or the act.
"""

from dataclasses import replace

from hc.act.dispatcher import Dispatched
from hc.act.overlay_state import cursor_point
from hc.session.resolver import ShownResolver


def attach(done: Dispatched, resolver: ShownResolver) -> Dispatched:
    if done.event != "ready" or done.act is None:
        return done
    target = done.act.body.target
    frame = resolver.frame(target.ref) if target is not None else resolver.focused_frame()
    point = cursor_point(frame)
    return done if point is None else replace(done, cursor=point)
