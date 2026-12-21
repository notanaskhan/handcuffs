"""F186 through the Session (contract § 3 steps 13, 14, 16; R2-5): the same decision in Live and Rehearsal,
the Live ticket binds the judged focus, and the run_turn path (hc run and the app tree's task body) agrees."""

from typing import Any

import pytest

from hc.act.dispatcher import WOULD
from hc.core.action import Verb
from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.observe.table import ElementTable, Row
from hc.safety import ledger, omnibox_pins
from hc.safety.gate import Mode, Outcome
from hc.safety.search_return import OMNIBOX_RETURN, SEARCH_RETURN
from hc.safety.tickets import TicketKeys
from hc.session.session import Session
from hc.session.stop import StopSwitch
from unit.safety.search_support import CHROME_LABEL, SYNTHETIC_PINS
from unit.session.run_support import action, element, labels_off, lines, observation, turn
from unit.session.test_session_live_mode import armed_state

pytestmark = pytest.mark.usefixtures("no_lost_tasks")
FIXTURE = AppRef(bundle_id="dev.hcfixture.FixtureApp", pid=42, name="FixtureApp")
CHROME = AppRef(bundle_id="com.google.Chrome", pid=42, name="Google Chrome")
FOCUSED = ("enabled", "editable", "focused")
FP = "fp_00000000000000c1"


def search_row(**kw: Any) -> Row:
    base: dict[str, Any] = {"label": "Search", "flags": frozenset(FOCUSED), "fingerprint": FP,
                            "container": "none", "subrole": "AXSearchField", "in_web": False,
                            "window_default_button": False}  # fmt: skip
    base.update(kw)
    role = base.pop("role", "AXTextField")
    return Row("e1", role, **base)


ROWS: dict[str, tuple[AppRef, Row]] = {
    "native-search": (FIXTURE, search_row()),
    "search-role": (FIXTURE, search_row(role="AXSearchField", subrole=None)),
    "combo-search": (FIXTURE, search_row(role="AXComboBox")),
    "web-search": (FIXTURE, search_row(in_web=True)),
    "plain-field": (FIXTURE, search_row(subrole=None, label="Title")),
    "combo-plain": (FIXTURE, search_row(role="AXComboBox", subrole=None)),
    "in-web-unknown": (FIXTURE, search_row(in_web=None)),
    "sheet": (FIXTURE, search_row(container="sheet")),
    "secure": (FIXTURE, search_row(secure=True, value=None)),
    "non-latin": (FIXTURE, search_row(label="検索")),
    "omnibox": (CHROME, search_row(subrole=None, label=CHROME_LABEL, value="lo-fi music")),
    "omnibox-js": (CHROME, search_row(subrole=None, label=CHROME_LABEL, value="javascript:x")),
    "omnibox-in-web": (CHROME, search_row(subrole=None, label=CHROME_LABEL, value="x", in_web=True)),
    "browser-search-js": (CHROME, search_row(value="javascript:x")),
    "default-button": (FIXTURE, search_row(window_default_button=True)),
    "default-button-unknown": (FIXTURE, search_row(window_default_button=None)),
}


def session(target: AppRef, live: Any, sink: list[str]) -> Session:
    keys = TicketKeys()
    keys.new_session()
    kw: dict[str, Any] = {"live": live} if live is not None else {}
    s = Session(target=target, self_bundle_ids=frozenset(), emit=sink.append, tickets=keys.issuer(),
                clock=FakeClock(), ui_language="en", stop=StopSwitch(), **kw)  # fmt: skip
    assert s.claim_target() is None
    return labels_off(s)  # F188: these rows pin F186 against the Sends-off profile they were written for


def steady(session: Session, table: ElementTable, target: AppRef) -> None:
    """run_support.steady, but the step observation is the target app's and keeps every F186 fact."""
    rows = [element(r.ref, r.role, r.label, flags=sorted(r.flags), fp=r.fingerprint, value=r.value,
                    secure=r.secure, container=r.container or "none", subrole=r.subrole, in_web=r.in_web,
                    window_default_button=r.window_default_button)
            for r in table.rows]  # fmt: skip
    later = iter(range(1, 10_000))
    session._turn_pid = target.pid

    async def observe(_action: Any = None) -> Any:
        body = observation(elements=rows).body
        app = body.app.model_copy(
            update={"pid": target.pid, "bundle_id": target.bundle_id, "name": target.name}
        )
        return body.model_copy(update={"gen": table.gen + next(later), "app": app})

    session.steps.observe = observe


async def decide(name: str, live: bool) -> tuple[Any, list[str], Session]:
    target, row = ROWS[name]
    table = ElementTable(7, target.name, "Window", True, "ok", "ax_rich", (row,))
    sink: list[str] = []
    s = session(target, armed_state() if live else None, sink)
    s.begin_turn(table, frozenset({"e1"}), language="en")
    assert s.ctx.mode is (Mode.LIVE if live else Mode.REHEARSAL)
    steady(s, table, target)
    done = await s.submit(action(Verb.KEYS, app=target, combo="return"))
    assert done.decision is not None, sink
    return done.decision, sink, s


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(ROWS))
async def test_live_equals_rehearsal(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(omnibox_pins, "PINS", SYNTHETIC_PINS)
    reh, printed, _ = await decide(name, live=False)
    live, _, _ = await decide(name, live=True)
    expected = reh.would if reh.outcome is Outcome.REHEARSE else reh.outcome
    assert live.outcome == expected
    if reh.outcome is Outcome.DENY:
        assert reh.would is None
    else:
        assert reh.outcome is Outcome.REHEARSE and reh.would is not None
        assert any(WOULD[reh.would] in line for line in printed)
    assert live.rule_ids == reh.rule_ids
    assert live.reasons == reh.reasons


EXPECTED = {
    "native-search": (Outcome.ALLOW, SEARCH_RETURN),
    "search-role": (Outcome.ALLOW, SEARCH_RETURN),
    "combo-search": (Outcome.ALLOW, SEARCH_RETURN),
    "web-search": (Outcome.ALLOW, SEARCH_RETURN),  # F187 (ADR 0055): the in-page card is a note now
    "non-latin": (Outcome.ALLOW, SEARCH_RETURN),  # F187: likewise
    "omnibox": (Outcome.ALLOW, OMNIBOX_RETURN),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(ROWS))
async def test_live_outcomes(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(omnibox_pins, "PINS", SYNTHETIC_PINS)
    d, _, _ = await decide(name, live=True)
    outcome, reason = EXPECTED.get(name, (Outcome.DENY, None))
    assert d.outcome is outcome, (d.rule_ids, d.reasons)
    if reason is None:
        assert SEARCH_RETURN not in d.reasons and OMNIBOX_RETURN not in d.reasons
    elif outcome is Outcome.ALLOW:
        assert all(r.startswith("note:") for r in d.reasons)  # an allow carries only note ids (F187)
    else:
        assert reason in d.reasons


@pytest.mark.asyncio
async def test_live_ticket_binds_the_judged_focus() -> None:
    d, _, _ = await decide("native-search", live=True)
    assert d.outcome is Outcome.ALLOW
    record = ledger.peek(d.decision_id)  # the act body recorded at gate time, before the stale mark
    assert record is not None and record.act_body is not None
    assert record.act_body["focus_fp"] == FP
    assert record.act_body["args"]["op"] == "keys"


# --- step 14: the run_turn path (hc run and the app tree's task body share it) ---------------------------


def wire(**kw: Any) -> dict[str, Any]:
    e = element("e1", "AXTextField", "Search", flags=FOCUSED, fp=FP)
    e.update({"subrole": "AXSearchField", "in_web": False, "window_default_button": False})
    e.update(kw)
    return e


@pytest.mark.asyncio
@pytest.mark.parametrize(("facts", "allowed"), [
    ({}, True),
    ({"subrole": None}, False),
    ({"in_web": None}, False),
    ({"container": "sheet"}, False),
    ({"window_default_button": True}, False),
    ({"window_default_button": None}, False),
])  # fmt: skip
async def test_run_turn_path_agrees(facts: dict[str, Any], allowed: bool) -> None:
    from unit.session.run_support import new_session

    s = labels_off(new_session())  # F188: the Sends-off profile these rows were written for
    t = await turn(lines("keys return"), session=s, reply=observation(elements=[wire(**facts)]))
    events = [e for e in t.events if e.get("event") in ("planned", "denied")]
    assert events, t.out
    text = "\n".join(t.out)
    if allowed:
        assert "denied" not in text, text
        assert SEARCH_RETURN in text or any(e.get("event") == "planned" for e in events)
    else:
        assert any(e.get("event") == "denied" for e in events), text


@pytest.mark.asyncio
async def test_spans_and_output_carry_no_canary() -> None:
    from unit.session.run_support import new_session

    s = new_session()
    reply = observation(elements=[wire(label="CANARYlabel42", value="CANARYvalue42")])
    t = await turn(lines("keys return"), session=s, reply=reply)
    assert "CANARY" not in repr(t.spans.rows)
    assert "CANARY" not in repr(t.events)
