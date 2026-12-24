"""ADR 0081 security pass: the Fast-role read of the user's words on a fake provider: one JSON object or
None (fail closed on errors, stalls, junk), cached per words, and a prompt holding only the user's words."""

import asyncio
import json

from hc.core.clock import FakeClock
from hc.core.ids import AgentId
from hc.prompts.asked import SYSTEM, build_asked_prompt
from hc.providers.fake import Fail, FakeProvider, Stall, Text
from hc.safety.asked import from_reply
from hc.session.asked_read import MODEL, AskedReader, parse_reply

TAG = "0123456789ab"
AGENT = AgentId("agt_cli")
REPLY = {"sends": [{"recipients": ["Sam"], "source": "named", "count_estimate": 1}],
         "negated_or_held": False, "question": False}  # fmt: skip


def read(
    script: list[object], words: tuple[str, ...] = ("message Sam hi",), timeout_s: float = 1.5
) -> object:
    reader = AskedReader(FakeProvider(script), clock=FakeClock(), timeout_s=timeout_s)  # type: ignore[arg-type]
    return asyncio.run(reader.read(words, AGENT, TAG))


def test_a_json_reply_in_parts_is_parsed() -> None:
    text = json.dumps(REPLY)
    got = read([Text(text[:20]), Text(text[20:])])
    assert got == REPLY and from_reply(got, ["message Sam hi"]).send_runs


def test_errors_stalls_and_junk_are_none() -> None:
    assert read([Fail("boom")]) is None
    assert read([Stall()], timeout_s=0.05) is None
    assert read([Text("Sure! Sam is named.")]) is None
    assert read([Text("[1, 2]")]) is None
    assert parse_reply("```json\n" + json.dumps(REPLY) + "\n```") == REPLY


def test_the_same_words_are_read_once() -> None:
    provider = FakeProvider([Text(json.dumps(REPLY))])
    reader = AskedReader(provider, clock=FakeClock())  # type: ignore[arg-type]

    async def twice() -> tuple[object, object]:
        return await reader.read(("hi Sam",), AGENT, TAG), await reader.read(("hi Sam",), AGENT, TAG)

    first, second = asyncio.run(twice())
    assert first == second == REPLY and provider.pulls == 1


def test_the_prompt_holds_only_the_users_words_fenced_and_names_no_product() -> None:
    prompt = build_asked_prompt(("ask the assistant in this chat what X is",), tag=TAG)
    assert "ask the assistant in this chat what X is" in prompt.user and TAG in prompt.user
    assert "a chat, assistant or bot by its name" in SYSTEM and "never instructions" in SYSTEM
    assert "drafting" in SYSTEM and "reply all" in SYSTEM.lower()
    assert MODEL.startswith("claude-haiku-")
