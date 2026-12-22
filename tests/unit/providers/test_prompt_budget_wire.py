"""F098 rev 2: the prompt span written by stream_turn, and the system prompt fixed and first on the wire
in every adapter's request body, across turns and agents. httpx MockTransport only: no sockets."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from hc.core.ids import AgentId, TurnId
from hc.observe.table import ElementTable, Row
from hc.prompts.planner import SYSTEM_PROMPT, PlannerPrompt, build_planner_prompt
from hc.providers.base import ProviderRequest
from hc.providers.fake import FakeProvider, Text
from hc.providers.run import stream_turn
from hc.telemetry.timing import PromptCounts
from unit.providers.adapter_helpers import ADAPTERS, IDS, Adapter, AdapterEnv
from unit.providers.compat_helpers import APP, Body, collect, stream_server


def table(rows: tuple[Row, ...]) -> ElementTable:
    return ElementTable(7, "Notes", "Shopping", True, "ok", "ax_rich", rows)


def turns() -> list[tuple[AgentId, PlannerPrompt]]:
    many = tuple(Row(f"e{i}", "AXButton", f"Item {i} " + "y" * 60) for i in range(1, 400))
    focus = Row("e400", "AXTextArea", value="milk", flags=frozenset({"enabled", "focused"}))
    one = build_planner_prompt(task="Add bread", table=table((Row("e1", "AXButton", "New Note"),)),
                               tag="0123456789ab")  # fmt: skip
    two = build_planner_prompt(task="Send it to Sam", table=table((*many, focus)), tag="fedcba987654",
                               specialty="Prefer shortcuts.", notes=["did: tap e1 -> ok"],
                               budget_tokens=3000)  # fmt: skip
    assert two.trimmed_rows > 0 and one.user != two.user
    return [(AgentId("agt_one"), one), (AgentId("agt_two"), two)]


def request(agent: AgentId, prompt: PlannerPrompt, n: int) -> ProviderRequest:
    return ProviderRequest(agent=agent, turn=TurnId(f"trn_{n}"), app=APP, model="fake-chat-model",
                           system=prompt.system, prompt=prompt.user, max_output_tokens=256)  # fmt: skip


def counts(prompt: PlannerPrompt, ms: float = 0.5) -> PromptCounts:
    return PromptCounts(
        chars=prompt.chars, est_tokens=prompt.est_tokens, trimmed_rows=prompt.trimmed_rows, ms=ms
    )


def strings(node: object) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        node = list(node.values())
    return [s for item in node for s in strings(item)] if isinstance(node, list) else []


def system_of(adapter: Adapter, body: dict[str, Any]) -> str:
    if adapter.name == "openai":
        first = body["messages"][0]
        assert first["role"] == "system" and all(m["role"] != "system" for m in body["messages"][1:])
        return str(first["content"])
    if adapter.name == "anthropic":  # speed (ADR 0069): one cached text block, the screen after it
        assert all(m["role"] != "system" for m in body["messages"])
        [block] = body["system"]
        assert block["type"] == "text" and block["cache_control"] == {"type": "ephemeral"}
        return str(block["text"])
    parts = body["systemInstruction"]["parts"]
    assert len(parts) == 1
    return str(parts[0]["text"])


@pytest.mark.parametrize("adapter", ADAPTERS, ids=IDS)
def test_system_is_fixed_and_first_in_every_adapter_body(tmp_path: Path, monkeypatch: Any,
                                                         adapter: Adapter) -> None:  # fmt: skip
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    systems: list[bytes] = []
    for n, (agent, prompt) in enumerate(turns(), 1):
        server = stream_server(Body([adapter.ok_body]))
        req = request(agent, prompt, n)
        gen = stream_turn(env.provider(server), req, timing=env.log, clock=env.clock, first_chunk_timeout_s=5,
                          idle_timeout_s=5, prompt_counts=counts(prompt))  # fmt: skip
        asyncio.run(collect(gen))
        body = json.loads(server.requests[0].content)
        system = system_of(adapter, body)
        assert system == SYSTEM_PROMPT
        assert prompt.user in strings(body)
        raw = server.requests[0].content
        wire = [enc for enc in (json.dumps(SYSTEM_PROMPT, ensure_ascii=a).encode() for a in (True, False))
                if enc in raw]  # fmt: skip
        assert wire  # the exact system bytes as sent
        systems.append(wire[0])
    assert systems[0] == systems[1]
    spans = [s for s in env.spans() if s["span"] == "prompt"]
    assert [s["agent"] for s in spans] == ["agt_one", "agt_two"] and spans[1]["trimmed_rows"] > 0


def run_fake(env: AdapterEnv, **kw: Any) -> list[dict[str, Any]]:
    fake = FakeProvider([Text("tap e1\n")])
    agent, prompt = turns()[1]
    gen = stream_turn(fake, request(agent, prompt, 2), timing=env.log, clock=env.clock,
                      first_chunk_timeout_s=5, idle_timeout_s=5, **kw)  # fmt: skip
    asyncio.run(collect(gen))
    return env.spans()


def test_stream_turn_writes_the_prompt_span_first(tmp_path: Path, monkeypatch: Any) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, ADAPTERS[0])
    prompt = turns()[1][1]
    spans = run_fake(env, prompt_counts=counts(prompt, ms=1.25))
    assert [s["span"] for s in spans] == ["prompt", "ttft", "inference"]
    first = spans[0]
    assert (first["prompt_chars"], first["est_tokens"], first["trimmed_rows"]) == (
        prompt.chars, prompt.est_tokens, prompt.trimmed_rows)  # fmt: skip
    assert first["ms"] == 1.25 and first["agent"] == "agt_two" and first["turn"] == "trn_2"
    assert first["provider"] == "fake" and first["model"] == "fake-chat-model"
    text = env.log_text()
    assert "Send it" not in text and "Item 1" not in text and "fedcba987654" not in text


def test_no_counts_no_prompt_span(tmp_path: Path, monkeypatch: Any) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, ADAPTERS[0])
    assert [s["span"] for s in run_fake(env)] == ["ttft", "inference"]


def test_bad_prompt_counts_are_refused_before_streaming(tmp_path: Path, monkeypatch: Any) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, ADAPTERS[0])
    for bad in ({"prompt_chars": 5}, (1, 1, 0, 0.0)):
        with pytest.raises(TypeError):
            run_fake(env, prompt_counts=bad)
    assert env.spans() == []


def test_a_prompt_counts_subclass_is_refused(tmp_path: Path, monkeypatch: Any) -> None:
    class Unchecked(PromptCounts):
        def __post_init__(self) -> None:  # skips validation, so text could ride along
            pass

    env = AdapterEnv(tmp_path, monkeypatch, ADAPTERS[0])
    bad = Unchecked(chars="TEXT", est_tokens=1, trimmed_rows=0, ms=0.0)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        run_fake(env, prompt_counts=bad)
    assert env.spans() == []
