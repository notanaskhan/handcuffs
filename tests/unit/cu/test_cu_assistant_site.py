"""v0.2: a send reading on an AI assistant's page just runs; the same press elsewhere still asks; the site
comes from the hit facts (read at hit time), never from the screenshot context."""

from typing import Any

import pytest

from .cu_support import FakeCu, call, facts, play, rig

pytestmark = pytest.mark.asyncio


def _prompt_box(site: str | None) -> Any:
    return facts("AXTextArea", "Message ChatGPT").model_copy(update={"site": site, "container": "none"})


def _send_button(site: str | None) -> Any:
    return facts("AXButton", "Send prompt").model_copy(update={"site": site, "container": "none"})


@pytest.mark.parametrize("site", ["chatgpt.com", "claude.ai", "gemini.google.com"])
async def test_return_in_an_assistant_prompt_box_just_runs(site: str) -> None:
    provider = FakeCu((call("key", text="Return"),), "ok")
    run = await play(rig(provider, hits=[_prompt_box(site)]))
    assert [m.body.member for m in run.link.of("input")] == ["key"]


async def test_the_send_button_on_an_assistant_page_just_runs() -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "ok")
    run = await play(rig(provider, hits=[_send_button("chatgpt.com")]))
    assert [m.body.member for m in run.link.of("input")] == ["left_click"]


@pytest.mark.parametrize("site", [None, "mail.google.com", "chatgpt.com.evil.example", "evilchatgpt.com"])
async def test_the_same_press_anywhere_else_still_asks(site: str | None) -> None:
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "ok")
    run = await play(rig(provider, hits=[_send_button(site)]))
    assert run.link.of("input") == []  # held for the send card


async def test_money_on_an_assistant_page_still_asks() -> None:
    pay = facts("AXButton", "Upgrade to Plus for $20").model_copy(update={"site": "chatgpt.com"})
    provider = FakeCu((call("left_click", coordinate=[5, 5]),), "ok")
    run = await play(rig(provider, hits=[pay]))
    assert run.link.of("input") == []
