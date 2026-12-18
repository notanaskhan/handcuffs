"""F185 T-J1 (contract § 5.2, with F062 on main): a replaced task's insert whose `act_result{verified}`
arrives after the cancel (the scope halts the session, which halts the ActSender) leaves its undo-journal
entry `uncertain`: settled once, never `applied` from a late result."""

from typing import Any

import pytest

from hc.act.journal import UNCERTAIN
from hc.session.act_send import STOPPED
from hc.wire.codec import Act
from unit.act.journal_support import result
from unit.session.test_act_send_journal import Rig

pytestmark = pytest.mark.asyncio


async def test_a_late_verified_result_after_the_cancel_never_applies() -> None:
    def cancel_then_late(r: Rig, a: Act) -> None:
        r.sender.halt()  # what TaskScope.cancel does through Session.halt
        r.sender.results.deliver(result(a, "verified", None, act_us=1200, range_=(5, 6)))

    r = Rig(cancel_then_late)
    done: Any = await r.sender.deliver(await r.ready())
    assert done.status == STOPPED and r.entry().status == UNCERTAIN
