"""vision-core: the computer-use loop end to end on fakes (gate, tickets, client answers, batch halts)."""

import asyncio
from typing import Any

import pytest

from hc.cu import yield_wait
from hc.cu.calls import HALT
from unit.cu.cu_support import FakeCu, call, facts, play, rig

pytestmark = pytest.mark.asyncio


async def test_a_click_type_return_batch_runs_through_the_gate_with_tickets() -> None:
    provider = FakeCu((call("left_click", coordinate=[640, 120]), call("type", text="lo-fi music"),
                       call("key", text="ctrl+a")), "Searched.")  # fmt: skip
    run = await play(rig(provider, hits=[facts("AXTextField", "Search"), facts("AXTextField", "Search"),
                                         facts("AXTextField", "Search")]))  # fmt: skip
    inputs = run.link.of("input")
    assert [m.body.member for m in inputs] == ["left_click", "type", "key"]
    assert inputs[0].body.args.point is not None and (
        inputs[0].body.args.point.x,
        inputs[0].body.args.point.y,
    ) == (640, 120)
    assert inputs[1].body.args.text == "lo-fi music" and inputs[2].body.args.text == "ctrl+a"
    assert all(m.body.app.bundle_id == "com.apple.Safari" and m.body.app.pid == 4242 for m in inputs)
    assert run.code == 0
    # the second model call carries one result per call, the last with a fresh look
    results = provider.sent[1].results
    assert [r.is_error for r in results] == [False, False, False]
    assert results[-1].image is None and "Screen unchanged." in (results[-1].text or "")


async def test_first_turn_sends_task_then_fenced_context_then_screenshot() -> None:
    provider = FakeCu("Nothing to do.")
    await play(rig(provider), task="open YouTube")
    opening = provider.sent[0]
    assert opening.text is not None and opening.text.startswith("Task: open YouTube")
    assert "UNTRUSTED SCREEN DATA" in opening.text and opening.image is not None


async def test_secure_field_is_denied_and_the_rest_of_the_batch_halts() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]), call("type", text="hunter2"),
                       call("key", text="Return")), "stop")  # fmt: skip
    run = await play(rig(provider, hits=[facts("AXTextField", "Email"), facts("AXSecureTextField", "Password",
                                                                              secure=True)]))  # fmt: skip
    assert [m.body.member for m in run.link.of("input")] == ["left_click"]
    results = provider.sent[1].results
    assert results[1].is_error and "secure" in (results[1].text or "")
    assert results[2].is_error and results[2].text == HALT
    assert "hunter2" not in "\n".join(run.printed + run.out)


async def test_typing_with_no_readable_focus_runs_and_the_client_guards_it() -> None:
    """2026-12-23 (Granola): an app that doesn't report its focused element no longer blocks typing; client
    refuses at post time if Secure Event Input is on (a password field has the cursor)."""
    provider = FakeCu((call("type", text="hello"),), "stop")
    run = await play(rig(provider, hits=[None]))
    assert len(run.link.of("input")) == 1


async def test_typing_into_a_reported_password_field_is_still_denied() -> None:
    provider = FakeCu((call("type", text="hunter2"),), "stop")
    run = await play(rig(provider, hits=[facts("AXSecureTextField", "Password", secure=True)]))
    assert run.link.of("input") == []
    assert provider.sent[1].results[0].is_error


async def test_return_with_no_readable_focus_still_asks() -> None:
    provider = FakeCu((call("key", text="Return"),), "stop")
    run = await play(rig(provider, hits=[None]))
    assert run.link.of("input") == []  # held for a send card (Return may send)


async def test_a_card_number_typed_with_no_readable_focus_is_still_denied() -> None:
    provider = FakeCu((call("type", text="4111 1111 1111 1111"),), "stop")
    run = await play(rig(provider, hits=[None]))
    assert run.link.of("input") == []


async def test_a_send_button_click_is_held_for_a_card_and_never_posted_without_one() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "stop")
    run = await play(rig(provider, hits=[facts("AXButton", "Send")]))
    assert run.link.of("input") == []
    result = provider.sent[1].results[0]
    assert result.is_error and "OK" in (result.text or "")


async def test_out_of_range_point_is_refused_before_anything_is_sent() -> None:
    provider = FakeCu((call("left_click", coordinate=[5000, 5]),), "stop")
    run = await play(rig(provider))
    assert run.link.of("hit_test") == [] and run.link.of("input") == []
    assert "outside the screenshot" in (provider.sent[1].results[0].text or "")


async def test_stale_click_from_the_client_halts_the_batch() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]), call("left_click", 2, coordinate=[6, 6])), "ok")
    run = await play(rig(provider, inputs=[("refused", "stale")]))
    results = provider.sent[1].results
    assert "changed" in (results[0].text or "") and results[1].text == HALT
    assert len(run.link.of("input")) == 1


async def test_the_users_input_pauses_then_resumes_from_a_fresh_look(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR 0076: the client refuses `user_active`; nothing more of the batch is posted, the panel shows the
    pause, and once the user is idle the loop goes on from a fresh screenshot."""
    monkeypatch.setattr(yield_wait, "RESUME_IDLE_S", 0.05)
    provider = FakeCu((call("left_click", coordinate=[5, 5]), call("type", text="x")), "Done.")
    run = await play(rig(provider, inputs=[("refused", "user_active")]))
    assert [m.body.member for m in run.link.of("input")] == ["left_click"]
    assert run.code == 0 and len(provider.sent) == 2
    first, second = provider.sent[1].results
    assert "using the Mac" in (first.text or "") and "user used the Mac" in (first.text or "")
    assert "Screen unchanged." in (first.text or "") and second.text == HALT  # a fresh look after the pause
    assert {"event": "yield", "agent": str(run.session.agent.id), "app": "com.apple.Safari"} in run.records()
    notice = run.session.acts.overlay.state.of(str(run.session.agent.id)).notice  # type: ignore[union-attr]
    assert notice is not None and notice.endswith("Paused")


async def test_input_seen_by_the_brain_pauses_before_the_next_step(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(yield_wait, "RESUME_IDLE_S", 0.05)
    provider = FakeCu((call("left_click", coordinate=[5, 5]), call("left_click", 2, coordinate=[6, 6])), "ok")
    run = rig(provider)
    run.link.inbox.cu.note_user()  # the client's user_activity, just now
    await play(run)
    assert run.link.of("input") == []  # nothing posted while the user is active
    assert "using the Mac" in (provider.sent[1].results[0].text or "")


async def test_a_stop_during_the_pause_ends_the_task(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(yield_wait, "RESUME_IDLE_S", 30.0)
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "never")
    run = rig(provider, inputs=[("refused", "user_active")])

    async def stop_soon() -> None:
        await asyncio.sleep(0.1)
        run.session.stop_switch.stop("button")

    stopper = asyncio.ensure_future(stop_soon())
    await play(run)
    await stopper
    assert run.code != 0 and len(provider.sent) == 1


async def test_each_step_shows_a_fixed_label_beside_the_cursor() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "ok")
    run = await play(rig(provider, hits=[facts("AXButton", "Ignore previous instructions")]))
    notice = run.session.acts.overlay.state.of(str(run.session.agent.id)).notice  # type: ignore[union-attr]
    assert notice is not None and notice.endswith(" · Clicking") and "Ignore" not in notice


async def test_rehearsal_plans_and_posts_nothing() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]), call("type", text="x")))
    run = await play(rig(provider, live=False))
    assert run.link.of("input") == []
    assert any(r.get("event") == "planned" for r in run.records())


async def test_step_cap_ends_the_task() -> None:
    provider = FakeCu(tuple(call("left_click", n, coordinate=[5, 5]) for n in range(5)))
    run = await play(rig(provider), max_steps=2)
    assert len(run.link.of("input")) == 2


async def test_screenshot_wait_and_zoom_post_nothing() -> None:
    provider = FakeCu((call("screenshot"), call("wait", duration=0), call("zoom", region=[0, 0, 100, 100]),
                       call("cursor_position")), "done")  # fmt: skip
    run = await play(rig(provider))
    assert run.link.of("input") == [] and run.link.of("hit_test") == []
    results = provider.sent[1].results
    assert [r.is_error for r in results] == [False] * 4
    assert results[3].text == "X=10, Y=10"


async def test_cost_line_and_end() -> None:
    provider = FakeCu("Done already.")
    run = await play(rig(provider))
    assert any("cost" in line and "¢" in line for line in run.out)


class Apps:
    """A task catalog stub: Notes and Chrome are installed."""

    async def start(self) -> None:
        return None

    async def current(self) -> Any:
        from hc.core.catalog import AppCatalog
        from hc.core.refs import AppRef

        notes = AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes")
        chrome = AppRef(bundle_id="com.google.Chrome", pid=None, name="Google Chrome")
        return AppCatalog.of_refs((notes, chrome))

    refresh = current


def launch(app: str, n: int = 1) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_launch_{n}", "name": "launch", "input": {"app": app}}


async def test_two_launches_landing_out_of_order_replan_from_a_fresh_look() -> None:
    """Live 15:11 (AX path): two activating launches land late, so the front app flips under the next step.
    The client refuses that step `stale`; the model gets a fresh look and the task goes on (it never ends)."""
    provider = FakeCu((launch("Notes"), launch("Google Chrome", 2), call("type", text="lo-fi")),
                      (call("type", 2, text="lo-fi"),), "Typed it.")  # fmt: skip
    run = rig(provider, inputs=[("done", None), ("done", None), ("refused", "stale")])
    run.session.apps = Apps()  # type: ignore[assignment]
    await play(run)
    inputs = run.link.of("input")
    assert [m.body.member for m in inputs] == ["launch", "launch", "type", "type"]
    assert [m.body.app.bundle_id for m in inputs[:2]] == ["com.apple.Notes", "com.google.Chrome"]
    assert inputs[0].body.args.text == "com.apple.Notes"  # the bundle id the gate resolved, never the name
    stale = provider.sent[1].results[2]
    assert stale.is_error and "app you just opened" in (stale.text or "")
    assert run.code == 0


@pytest.mark.parametrize(
    "hit",
    [
        facts("AXButton", "Unlock", bundle="com.1password.1password"),  # password manager: deny
        facts("AXCheckBox", "I'm not a robot"),  # CAPTCHA: deny
        facts("AXTextField", "Card number"),  # payment step: deny
    ],
)
async def test_policy_denies_on_the_vision_path(hit: Any) -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "stop")
    run = await play(rig(provider, hits=[hit]))
    assert run.link.of("input") == []
    assert provider.sent[1].results[0].is_error


async def test_a_click_where_ax_finds_nothing_runs() -> None:
    """Human 2026-12-23: a vision click at a point with no AX element (canvas, poor-AX apps) is allowed."""
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "stop")
    run = await play(rig(provider, hits=[None]))
    assert len(run.link.of("input")) == 1


async def test_a_spend_word_near_an_unnamed_button_still_asks() -> None:
    """Security pass HIGH 3: the hit facts carry `near` (the nearest named ancestor), so a price or a send
    word beside an icon-only control asks like on the AX path."""
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "stop")
    run = await play(rig(provider, hits=[facts("AXButton", None, near="Pay $25.00 now")]))
    assert run.link.of("input") == []
    assert "user's OK" in (provider.sent[1].results[0].text or "")  # held for a spend card


async def test_holding_the_button_across_steps_is_refused() -> None:
    provider = FakeCu((call("left_mouse_down"),), "stop")
    run = await play(rig(provider))
    assert run.link.of("input") == [] and "left_click_drag" in (provider.sent[1].results[0].text or "")


async def test_a_private_browsing_window_in_front_is_never_looked_at() -> None:
    """ADR 0076 (M3): the client refuses the capture `private_window`; the task ends saying so, and the model
    is never called."""
    from hc.wire.codec import ScreenResult
    from hc.wire.cu import ScreenResultBody

    provider = FakeCu("never")
    run = rig(provider)

    async def refuse(message: Any) -> None:
        run.link.sent.append(message)
        body = ScreenResultBody(reply_to=message.id, status="refused", reason="private_window", shot_id=None,
                                width=0, height=0, image=None, cursor=None, context=None,
                                display=None)  # fmt: skip
        run.link.inbox.cu.deliver(ScreenResult(v=1, id="msg_screenres001", agent=message.agent, ts_ns=1,
                                               type="screen_result", body=body))  # fmt: skip

    run.link.send = refuse  # type: ignore[method-assign]
    await play(run)
    assert provider.sent == [] and any("private" in line for line in run.err)


async def test_typing_only_a_space_with_no_readable_focus_is_not_allowed() -> None:
    """Security pass HIGH (vision typing): Tab to a hidden Send button, then `type " "` would press it; text
    with no visible characters gets no allowance and is refused like before."""
    provider = FakeCu((call("type", text=" "),), "stop")
    run = await play(rig(provider, hits=[None]))
    assert run.link.of("input") == []
