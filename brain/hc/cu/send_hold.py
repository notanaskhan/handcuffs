"""Phase A (docs/general-agent.md § 7, ADR 0081): "Sending in 3... say cancel".

A send the user's own words asked for just runs (hc.safety.asked; the gate's
`note:always_confirm.send_asked`).
On the vision path its final action is held HOLD_S seconds first and announced, so the user can still stop it:
1. the gate's ready input is taken back out of the outbox (a ticket lives 2 s, shorter than the hold), so
   nothing can be posted during the countdown;
2. the announcement: the cursor label "Atlas · Sending in 3s, say cancel" (fixed text) and one JSON record
   `{"event": "send_hold", "agent", "app", "ms"}` for the app (the progress feed ignores it today; app channel
   proposal: a progress kind `sending` shown as a toast, wired by the app later);
3. a stop or double-Esc, or anything the user says meanwhile (a queued follow-up: "cancel", "wait", "no,
   say..."), cancels: the step answers NOT_SENT and nothing was posted;
4. otherwise the element is hit-tested again (security pass MEDIUM): any change in its facts cancels
(CHANGED);
   then the step goes through the gate again (a fresh decision and ticket on the same hit facts; the
client
   still re-checks the element at post time) and is posted. The step's answer says "done" only after the
   client
   reported it done: nothing claims "Sent" before the post completed. An app's own undo is not assumed.

`ask_by_voice` is the seam for the next phase: a send that still asks (the user didn't ask for it, > 5
recipients, nobody named) will be asked by voice there; in Phase A it returns None and the card is shown.
"""

import asyncio
import json
import time
import weakref
from typing import Any, Final

from hc.act.dispatcher import Dispatched
from hc.core.printable import safe_text
from hc.cu import recipient
from hc.safety.asked import NOTE_RULE
from hc.safety.confirm_rules import SEND_RULE
from hc.safety.gate import NOTE
from hc.session import heard

SEND_RULES: Final = (SEND_RULE, "name_floor.send", "label.sends")
_POSTED: weakref.WeakKeyDictionary[Any, int] = weakref.WeakKeyDictionary()
HOLD_S: Final = 3.0
TICK_S: Final = 0.05
ASKED: Final = f"{NOTE}{NOTE_RULE}"
# human 2026-12-25 "never ask" for sends: every send that runs by the send flip gets the same countdown
FLIPPED: Final = f"{NOTE}{SEND_RULE}"
STOPPED: Final = "Stopped by the user."
NOT_SENT: Final = (
    "Not sent: the user spoke during the send countdown. Read what they added before doing anything else."
)
LABEL: Final = "Sending in 3s, say cancel"
CHANGED: Final = "Not sent: the screen changed during the send countdown. Take a screenshot and check first."


def wants(done: Dispatched) -> bool:
    """A Live, ready computer-use input whose allow came from the user's asked-for send."""
    decision = done.decision
    return (
        done.event == "ready"
        and done.input is not None
        and decision is not None
        and (ASKED in decision.reasons or FLIPPED in decision.reasons)
    )


def wants_note(done: Dispatched) -> bool:
    """Any decision (a ready one, or the re-gated one after the hold) carrying the asked-send note."""
    return done.decision is not None and ASKED in done.decision.reasons


def spend(session: Any, done: Dispatched, status: str) -> None:
    """Re-check MEDIUM: every posted asked send spends its budget, whatever the client answered (a send that
    went out but answered "failed" or "no_answer" can't be retried for free). ADR 0086 security pass M3: every
    posted send-class step is counted per session (`posted`), so the loop never hands a task that already
    sent to another model."""
    if wants_note(done) and status != "not_sent":
        heard.spent(session)
    if status != "not_sent" and is_send(done):
        _POSTED[session] = _POSTED.get(session, 0) + 1


def is_send(done: Dispatched) -> bool:
    """A send-class decision: a send rule fired or noted (asked, flipped, a card's rule, a send floor)."""
    decision = done.decision
    if decision is None:
        return False
    marks = (*decision.rule_ids, *decision.reasons)
    return any(rule in mark for mark in marks for rule in SEND_RULES)


def posted(session: Any) -> int:
    """Send-class steps this session posted."""
    return _POSTED.get(session, 0)


def record(agent: str, app: str, ms: int) -> str:
    return json.dumps({"event": "send_hold", "agent": agent, "app": app, "ms": ms}, sort_keys=True,
                      ensure_ascii=True, separators=(",", ":"))  # fmt: skip


async def countdown(runner: Any, done: Dispatched, app: str, *, hit: Any = None,
                    probe: tuple[int, int] | None = None,
                    elementless: bool = False) -> str | None:  # fmt: skip
    """Takes the ready input back, announces, waits, then hit-tests again. None: the send may go (re-gated by
    the caller); else the step's fixed answer (stopped, the user spoke, or the screen changed).
    `elementless` (ADR 0085: an integration step, e.g. moving an event with attendees): nothing on screen is
    pressed, so there is no element to hit-test again; the client re-reads the judged facts instead."""
    session, acts = runner.session, runner.session.acts
    if done.input is not None:
        acts.outbox.discard(done.input)
    agent = str(session.agent.id)
    hold = float(getattr(runner, "hold_s", HOLD_S))
    acts.emit(record(agent, app, int(hold * 1000)))
    overlay = getattr(acts, "overlay", None)
    if overlay is not None:
        name = safe_text(" ".join(str(session.agent.name).split()), 16) or "Agent"
        overlay.state.noticed(agent, f"{name} · {LABEL}")
    end = time.monotonic() + hold
    while True:
        if session.stopped or runner.state.stopped:
            runner.state.stopped = True
            return STOPPED
        if runner.spoke():
            return NOT_SENT
        left = end - time.monotonic()
        if left <= 0:
            return None if elementless else await _same(runner, hit, probe)
        await asyncio.sleep(min(TICK_S, left))


async def _same(runner: Any, hit: Any, probe: tuple[int, int] | None) -> str | None:
    """Security pass MEDIUM: after the hold the element is hit-tested afresh; any change in its facts (the
    fingerprint, app, pid, role, label, window container) cancels the send."""
    shot = runner.state.shot
    if hit is None or hit.body.facts is None or shot is None or shot.result.body.shot_id is None:
        return CHANGED
    fresh = await runner.client.hit(shot.result.body.shot_id, probe)
    if fresh is None or fresh.body.status != "ok" or fresh.body.facts != hit.body.facts:
        return CHANGED
    if runner.session.stopped or runner.state.stopped:
        runner.state.stopped = True
        return STOPPED
    # re-check HIGH 2: a fresh look must show the send lands where the user said; else the card returns
    asked = runner.session.ctx.asked
    look = await runner.client.screen("turn", None)
    context = look.body.context if look is not None and look.body.status == "ok" else None
    if not recipient.verified(context, fresh.body.facts, asked.names, asked.here, runner.state.start_title):
        heard.taint(runner.session)  # no asked send left: the re-gate below shows the card
    return None


def ask_by_voice(action: Any, done: Dispatched) -> Any:
    """Phase B seam: ask a held send by voice (a spoken yes). Phase A: None, the card is shown."""
    del action, done
    return None


__all__ = ["HOLD_S", "NOT_SENT", "ask_by_voice", "countdown", "record", "wants"]
