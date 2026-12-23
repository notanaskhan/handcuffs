"""vision-core: the computer-use loop end to end on fakes (gate, tickets, client answers, batch halts)."""

import pytest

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


async def test_typing_with_no_readable_focus_is_denied() -> None:
    provider = FakeCu((call("type", text="hello"),), "stop")
    run = await play(rig(provider, hits=[None]))
    assert run.link.of("input") == []
    assert provider.sent[1].results[0].is_error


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


async def test_user_activity_pauses_the_task() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "never")
    run = await play(rig(provider, inputs=[("refused", "user_active")]))
    assert run.code != 0 and any("using the Mac" in line for line in run.err)
    assert len(provider.sent) == 1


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
