"""Shared fakes for the F089 capability-check tests: routes built from parsed configs, MockTransport clients
registered with the pool, a counting transport, and a FakeClock-driven sleep. Offline; the dummy key is
only ever set through monkeypatch (never the real env or Keychain)."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from hc.core.clock import FakeClock
from hc.providers.pool import ClientPool
from hc.providers.routing_config import JobRoute, RoutingConfig, parse_routing

DUMMY_KEY = "sk-test-DUMMY0000capabilitykey00000000"
KEY_ENVS = {"anthropic": "HC_ANTHROPIC_KEY", "openrouter": "HC_OPENROUTER_KEY", "openai": "HC_OPENAI_KEY",
            "gemini": "HC_GEMINI_KEY", "ollama": "HC_OLLAMA_KEY", "lmstudio": "HC_LMSTUDIO_KEY",
            "vllm": "HC_VLLM_KEY"}  # fmt: skip
URLS = {"anthropic": "https://api.anthropic.com", "openrouter": "https://openrouter.ai/api/v1",
        "openai": "https://api.openai.com/v1", "gemini": "https://generativelanguage.googleapis.com",
        "ollama": "http://localhost:11434/v1", "lmstudio": "http://localhost:1234/v1",
        "vllm": "http://localhost:8000/v1"}  # fmt: skip
MODELS = {"anthropic": "fake-claude-model", "openrouter": "vendor/fake-model", "openai": "fake-chat-model",
          "gemini": "fake-gemini-model", "ollama": "llama3.2:3b", "lmstudio": "vendor/fake-lm",
          "vllm": "fake-vllm-model"}  # fmt: skip


def config(provider: str = "anthropic", *, decisions: dict[str, Any] | None = None,
           **settings: Any) -> RoutingConfig:  # fmt: skip
    planner = {"provider": provider, "model": MODELS[provider], **settings}
    data: dict[str, Any] = {"planner": planner}
    if decisions is not None:
        data["decisions"] = decisions
    return parse_routing(data)


def route(provider: str = "anthropic", **settings: Any) -> JobRoute:
    got = config(provider, **settings).route("planner")
    assert got is not None
    return got


@dataclass
class Recorder:
    """A MockTransport handler: canned replies by (method, path), and every request seen."""

    replies: dict[tuple[str, str], httpx.Response | Callable[[httpx.Request], httpx.Response]] = field(
        default_factory=dict
    )
    seen: list[httpx.Request] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        reply = self.replies.get((request.method, request.url.raw_path.decode("ascii")))
        if reply is None:
            return httpx.Response(404, json={"error": "not found"})
        return reply(request) if callable(reply) else reply


def json_reply(obj: object, status: int = 200, **headers: str) -> httpx.Response:
    return httpx.Response(status, content=json.dumps(obj).encode(),
                          headers={"content-type": "application/json", **headers})  # fmt: skip


def mock_client(recorder: Recorder) -> httpx.AsyncClient:
    client = httpx.AsyncClient(transport=httpx.MockTransport(recorder), follow_redirects=False,
                               trust_env=False)  # fmt: skip
    return ClientPool.register_for_tests(client)


def source(client: httpx.AsyncClient | None) -> Callable[[str, JobRoute], httpx.AsyncClient | None]:
    return lambda job, route: client


def advancing_sleep(clock: FakeClock) -> Callable[[float], Any]:
    async def sleep(seconds: float) -> None:
        clock.advance(int(seconds * 1e9))

    return sleep


ANTHROPIC_CAPS = {"id": "fake-claude-model", "type": "model", "display_name": "Fake",
                  "capabilities": {"image_input": {"supported": True},
                                   "pdf_input": {"supported": True}}}  # fmt: skip


def anthropic_caps(supported: object) -> dict[str, Any]:
    return {**ANTHROPIC_CAPS, "capabilities": {"image_input": {"supported": supported}}}
