"""ADR 0056 (batch B sitting 3): a put's focus re-bound from its step check's fresh observation.

After any app-touching action the turn's focus is stale (resolver.after), so a later put's ticket had no
judged focus and the client refused it (`focus_changed`). The step check already observes fresh before every
put; when exactly one element is focused there and it is the put's own judged target, that fingerprint is
the put's focus. `focused()` stays stale (keys and every gate stage still see an unknown focus), the re-bind
is for one action id only, and the ticket only uses it when it equals the put's target fingerprint.
"""

from types import SimpleNamespace
from typing import Any

from hc.core.action import Verb
from hc.observe.table import ElementTable, Row
from hc.safety import ticket_body
from hc.session.refocus import Judged
from hc.session.resolver import ShownResolver
from hc.session.step_check import verdict
from hc.wire.observe import ObservationBody
from unit.session.run_support import action, element, observation

E7 = "fp_0123456789abcdef"
E1 = "fp_00000000000000a1"
ROWS = (
    Row("e1", "AXButton", "New Note", fingerprint=E1),
    Row("e7", "AXTextArea", None, "draft", "Shopping", flags=frozenset({"enabled", "focused", "editable"}),
        fingerprint=E7),
)  # fmt: skip
TABLE = ElementTable(41, "Notes", "Shopping", True, "ok", "ax_rich", ROWS)


def stale_resolver() -> ShownResolver:
    """The turn's view after a first put: focus marked stale."""
    resolver = ShownResolver()
    resolver.load(TABLE, frozenset({"e1", "e7"}))
    resolver.after(action(Verb.PUT, "e7", text="a", at="end"))
    assert resolver.focused() is None
    return resolver


def fresh(focused: tuple[str, ...]) -> ObservationBody:
    def flags(ref: str) -> tuple[str, ...]:
        return ("enabled", "editable", "focused") if ref in focused else ("enabled", "editable")

    rows = [element("e1", "AXButton", "New Note", fp=E1, flags=flags("e1")),
            element("e7", "AXTextArea", None, fp=E7, flags=flags("e7"))]  # fmt: skip
    return observation(elements=rows).body.model_copy(update={"gen": 42})


def check(body: ObservationBody, act: Any) -> Any:
    return verdict(body, Judged(41, E7, E7), act, bundle="com.apple.Notes", pid=4242, waited=False)


def focus_fp(resolver: ShownResolver, act: Any) -> str | None:
    return ticket_body._focus_fp(act, SimpleNamespace(resolver=resolver))  # type: ignore[arg-type]


def test_a_passing_step_check_reports_the_one_focused_fingerprint() -> None:
    put = action(Verb.PUT, "e7", text="b", at="end")
    assert check(fresh(("e7",)), put).focused == E7
    assert check(fresh(("e1",)), put).focused == E1
    assert check(fresh(()), put).focused is None
    assert check(fresh(("e1", "e7")), put).focused is None  # several: unknown


def test_the_focus_is_not_part_of_the_verdict() -> None:
    put = action(Verb.PUT, "e7", text="b", at="end")
    assert check(fresh(("e7",)), put) == check(fresh(("e1",)), put)


def test_a_rebound_put_focus_is_its_target() -> None:
    resolver = stale_resolver()
    put = action(Verb.PUT, "e7", text="b", at="end")
    assert focus_fp(resolver, put) is None  # the bug: no judged focus after the first put
    resolver.rebind_put_focus(put, E7)
    assert focus_fp(resolver, put) == E7
    assert resolver.focused() is None  # the gate's focus view stays stale


def test_the_rebind_is_for_one_action_and_ends_with_it() -> None:
    resolver = stale_resolver()
    put = action(Verb.PUT, "e7", text="b", at="end")
    other = action(Verb.PUT, "e7", text="c", at="end")
    resolver.rebind_put_focus(put, E7)
    assert focus_fp(resolver, other) is None
    resolver.after(put)
    assert focus_fp(resolver, put) is None
    resolver.rebind_put_focus(put, E7)
    resolver.load(TABLE, frozenset({"e1", "e7"}))  # a new turn: the turn's own focus again
    resolver.after(other)
    assert focus_fp(resolver, put) is None
    resolver.rebind_put_focus(put, E7)
    resolver.clear()
    assert focus_fp(resolver, put) is None


def test_a_rebind_that_is_not_the_target_or_not_a_put_is_ignored() -> None:
    resolver = stale_resolver()
    put = action(Verb.PUT, "e7", text="b", at="end")
    resolver.rebind_put_focus(put, E1)  # focus on another element: never the put's focus
    assert focus_fp(resolver, put) is None
    keys = action(Verb.KEYS, combo="a")
    resolver.rebind_put_focus(keys, E7)
    assert focus_fp(resolver, keys) is None  # keys keep the one-keystroke-per-observation rule
    tap = action(Verb.TAP, "e7")
    resolver.rebind_put_focus(tap, E7)
    assert focus_fp(resolver, tap) is None
