"""The session's own refusals, before the gate (F030, F042, F098, F179): one fixed human line and one JSON
record. Ids, names and the ref only (escaped and capped); no pid, no title, nothing the app wrote."""

import json
from collections.abc import Callable
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.core.action import Action
from hc.core.ids import TurnId
from hc.core.printable import safe_text
from hc.safety.focus_moved import FOCUS_MOVED, RECHECK_FAILED, STALE_TARGET

# web-act: refusals the run answers with a fresh look and a re-plan (step_end.refused_step). Their record
# carries `"replan": true`, so the app's step list (hc.app.progress, which reads only the plain denied shape)
# never shows them as "Not allowed": nothing was refused by the rules, the screen just changed.
REPLAN_RULES = frozenset({"deny.plan_stale", STALE_TARGET, FOCUS_MOVED, RECHECK_FAILED})


def refuse(emit: Callable[[str], None], action: Action, rule_id: str, why: str) -> Dispatched:
    who = f"[{safe_text(action.agent.name, 40)} · {safe_text(action.app.name, 40)}]"
    target = safe_text(action.target or "", 16)
    emit(f"denied: {rule_id}  {who} {action.verb.value} {target}  ({why})")
    record: dict[str, Any] = {
        "event": "denied", "turn": _str(action.turn), "line_no": action.line_no, "action_id": None,
        "decision_id": None, "agent": str(action.agent.id), "app": action.app.bundle_id,
        "verb": action.verb.value, "target": target, "args": {}, "outcome": "deny", "would": None,
        "rule_ids": [rule_id],
    }  # fmt: skip
    if rule_id in REPLAN_RULES:
        record["replan"] = True
    emit(json.dumps(record, sort_keys=True, ensure_ascii=True, separators=(",", ":")))
    return Dispatched(None, "denied")


def _str(turn: TurnId | None) -> str | None:
    return None if turn is None else str(turn)
