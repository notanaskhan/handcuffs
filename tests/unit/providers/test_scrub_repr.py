"""F087: reprs of requests, adapter configs, adapters, the stream core and routing never show headers, keys,
key env names or key values, nor the prompt, system text or image bytes (fake key-shaped values only)."""

import asyncio
import dataclasses
import traceback
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.providers.anthropic import AnthropicConfig
from hc.providers.base import ProviderError, ProviderRequest
from hc.providers.gemini import GeminiConfig
from hc.providers.http_stream import HTTPStream
from hc.providers.openai_compat import OpenAICompatConfig
from hc.providers.routing_config import JobRoute, RoutingConfig
from unit.providers.adapter_helpers import ADAPTERS, IDS, Adapter, AdapterEnv
from unit.providers.compat_helpers import PNG, Server, failure, request

SECRET_PROMPT = "type my password sk-FAKEnotreal0004 into the field"
SYSTEM = "You are a fake planner with system text zq7system."


def shown(obj: object) -> list[str]:
    return [repr(obj), str(obj)]


def test_request_repr_leaves_out_system_prompt_and_images() -> None:
    req = request(prompt=SECRET_PROMPT, system=SYSTEM, images=(PNG, PNG))
    for text in shown(req):
        for hidden in ("FAKEnotreal", "password", "zq7system", "fake-png", "PNG"):
            assert hidden not in text, hidden
    assert "fake-chat-model" in repr(req) and "images=2" in repr(req)
    assert f"prompt={len(SECRET_PROMPT)} chars" in repr(req)
    assert type(req).__repr__ is not object.__repr__ and "__repr__" in vars(ProviderRequest)


CONFIGS = [
    lambda env: OpenAICompatConfig(base_url="https://api.example.test/v1", key_env=env, name="openai"),
    lambda env: AnthropicConfig(base_url="https://api.example.test", key_env=env),
    lambda env: GeminiConfig(base_url="https://api.example.test", key_env=env),
]


@pytest.mark.parametrize("make", CONFIGS, ids=["openai", "anthropic", "gemini"])
def test_adapter_config_repr_has_no_key_env_or_value(monkeypatch: Any, make: Any) -> None:
    monkeypatch.setenv("HC_REPRTEST_KEY", "sk-FAKEnotreal0005")
    config = make("HC_REPRTEST_KEY")
    key_env = next(f for f in dataclasses.fields(config) if f.name == "key_env")
    assert key_env.repr is False
    for text in shown(config):
        assert "HC_REPRTEST" not in text and "FAKEnotreal" not in text


def test_routing_reprs_have_no_config(monkeypatch: Any) -> None:
    monkeypatch.setenv("HC_OPENAI_REPRTEST", "sk-FAKEnotreal0006")
    config = OpenAICompatConfig(base_url="https://proxy.example.test/v1", key_env="HC_OPENAI_REPRTEST",
                                name="openai")  # fmt: skip
    route = JobRoute("openai", "fake-chat-model", config)
    routing = RoutingConfig({"planner": route})
    assert next(f for f in dataclasses.fields(route) if f.name == "adapter_config").repr is False
    for text in shown(route) + shown(routing):
        for hidden in ("HC_", "FAKEnotreal", "://", "proxy.example.test"):
            assert hidden not in text, hidden


@pytest.mark.parametrize("adapter", ADAPTERS, ids=IDS)
def test_adapter_and_core_reprs_are_clean(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    provider = env.provider(None, base_url="https://api.example.test")
    core = HTTPStream(httpx.URL("https://api.example.test/v1?alt=sse"), clock=env.clock, client=None,
                      new_client=httpx.AsyncClient, total_s=5)  # fmt: skip
    for obj in (provider, core):
        for text in shown(obj):
            for hidden in (adapter.key, adapter.env_var, "HC_", "api.example.test", "header", "alt=sse"):
                assert hidden not in text, (obj, hidden)
        assert "__repr__" in vars(type(obj))
    assert adapter.name in repr(provider)


@pytest.mark.parametrize("adapter", ADAPTERS, ids=IDS)
def test_capture_locals_through_the_adapter_frames(
    tmp_path: Path, monkeypatch: Any, adapter: Adapter
) -> None:
    def boom(req: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"echo {req.headers}")

    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    for wrap in (False, True):
        provider = env.provider(Server(boom))
        gen = env.run(provider, request(prompt=SECRET_PROMPT)) if wrap else provider.stream(request())
        err = asyncio.run(failure(gen))[1]
        assert isinstance(err, ProviderError)
        text = "".join(traceback.TracebackException.from_exception(err, capture_locals=True).format())
        for hidden in (adapter.key, "FAKEnotreal", "password", adapter.env_var):
            assert hidden not in text, hidden
