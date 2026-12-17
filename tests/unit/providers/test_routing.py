"""F088: Router builds one adapter per job at load, labels each job local/cloud, and lists cloud hosts.
httpx MockTransport only: no sockets."""

import asyncio
import os
from pathlib import Path

import httpx
import pytest
from hc.providers.pool import ClientPool

from hc.core.clock import FakeClock
from hc.providers.anthropic import AnthropicProvider
from hc.providers.base import ProviderError
from hc.providers.gemini import GeminiProvider
from hc.providers.openai_compat import OpenAICompatProvider
from hc.providers.routing import JobRoute, OnDeviceSTT, Router, load_router
from unit.providers import compat_helpers as compat
from unit.providers.routing_helpers import (
    ALL_CLOUD_CUSTOM,
    ANTHROPIC_ENV,
    CLOUD_PLANNER_LOCAL_DECISIONS,
    FAKE_KEY,
    GOLDENS,
    LOCAL_PLANNER_ONLY,
    load,
    write,
)


class Factory:
    """Hands each job a MockTransport client and records what was asked for and sent."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.sent: list[httpx.Request] = []

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        self.sent.append(request)
        return httpx.Response(500, content=b"{}")

    def __call__(self, job: str, route: JobRoute) -> httpx.AsyncClient:
        self.calls.append((job, route.provider_name))
        client = httpx.AsyncClient(transport=httpx.MockTransport(self._handle), trust_env=False)
        return ClientPool.register_for_tests(client)  # F090: only pool-issued clients are accepted


async def _send(provider: object, model: str) -> None:
    stream = provider.stream(compat.request(model=model))  # type: ignore[attr-defined]
    with pytest.raises(ProviderError):
        async for _ in stream:
            pass


@pytest.fixture
def key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ANTHROPIC_ENV, FAKE_KEY)


def test_cloud_planner_local_decisions_route_to_their_adapters(tmp_path: Path, key: None) -> None:
    factory = Factory()
    router = Router(load(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS), clock=FakeClock(), client_factory=factory)
    planner, decisions = router.provider_for("planner"), router.provider_for("decisions")
    assert isinstance(planner, AnthropicProvider)
    assert isinstance(decisions, OpenAICompatProvider) and decisions.name == "ollama"
    assert isinstance(router.provider_for("stt"), OnDeviceSTT)
    asyncio.run(_send(planner, "fake-claude-model"))
    asyncio.run(_send(decisions, "llama3.2:3b"))
    urls = [str(r.url) for r in factory.sent]
    assert urls == ["https://api.anthropic.com/v1/messages", "http://localhost:11434/v1/chat/completions"]
    assert factory.sent[0].headers["x-api-key"] == FAKE_KEY
    assert "authorization" not in factory.sent[1].headers  # local: no key unless send_key_locally


def test_gemini_and_custom_openai_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_OPENAI_WORK", FAKE_KEY)
    monkeypatch.setenv("HC_GEMINI_KEY", "AIza-test-FAKE0000routing0000000")
    factory = Factory()
    router = Router(load(tmp_path, ALL_CLOUD_CUSTOM), clock=FakeClock(), client_factory=factory)
    planner, decisions = router.provider_for("planner"), router.provider_for("decisions")
    assert isinstance(planner, OpenAICompatProvider) and planner.name == "openai"
    assert isinstance(decisions, GeminiProvider)
    asyncio.run(_send(planner, "fake-chat-model"))
    asyncio.run(_send(decisions, "fake-gemini-model"))
    assert [r.url.host for r in factory.sent] == ["localhost.evil.com", "generativelanguage.googleapis.com"]
    assert factory.sent[1].url.path == "/v1beta/models/fake-gemini-model:streamGenerateContent"


def test_adapters_built_once_at_load_and_cached(tmp_path: Path) -> None:
    factory = Factory()
    router = Router(load(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS), clock=FakeClock(), client_factory=factory)
    assert factory.calls == [("planner", "anthropic"), ("decisions", "ollama")]
    assert router.provider_for("planner") is router.provider_for("planner")
    assert router.provider_for("decisions") is router.provider_for("decisions")
    assert len(factory.calls) == 2


def test_no_factory_means_adapter_made_clients(tmp_path: Path) -> None:
    router = Router(load(tmp_path, LOCAL_PLANNER_ONLY), clock=FakeClock())
    assert isinstance(router.provider_for("planner"), OpenAICompatProvider)


def test_client_that_follows_redirects_refused(tmp_path: Path) -> None:
    def factory(job: str, route: JobRoute) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)),
                                 follow_redirects=True)  # fmt: skip

    with pytest.raises(ValueError, match="must not follow redirects"):
        Router(load(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS), clock=FakeClock(), client_factory=factory)


def test_absent_decisions_is_none(tmp_path: Path) -> None:
    router = Router(load(tmp_path, LOCAL_PLANNER_ONLY), clock=FakeClock())
    assert router.provider_for("decisions") is None


def test_unknown_job_is_a_caller_error(tmp_path: Path) -> None:
    router = Router(load(tmp_path, LOCAL_PLANNER_ONLY), clock=FakeClock())
    with pytest.raises(ValueError, match="unknown job"):
        router.provider_for("speech")  # type: ignore[call-overload]


def test_after_load_nothing_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rev 2 item 6: once loaded, no missing key, edited file or deleted file is a config error."""
    path = write(tmp_path, CLOUD_PLANNER_LOCAL_DECISIONS)
    router = load_router(path, clock=FakeClock())
    monkeypatch.delenv(ANTHROPIC_ENV, raising=False)
    path.write_text("not toml [", encoding="utf-8")
    os.chmod(path, 0o666)
    path.unlink()
    for job in ("planner", "decisions", "stt"):
        router.provider_for(job)  # type: ignore[call-overload]
    assert router.labels() and router.destinations() == ("api.anthropic.com",)


@pytest.mark.parametrize(("text", "golden", "hosts"), GOLDENS)
def test_label_goldens(tmp_path: Path, text: str, golden: str, hosts: tuple[str, ...]) -> None:
    router = Router(load(tmp_path, text), clock=FakeClock())
    assert router.labels() == golden
    assert router.destinations() == hosts


@pytest.mark.parametrize(("text", "golden", "hosts"), GOLDENS)
def test_labels_hold_no_url_key_or_env(
    tmp_path: Path, text: str, golden: str, hosts: tuple[str, ...]
) -> None:
    labels = Router(load(tmp_path, text), clock=FakeClock()).labels()
    for forbidden in ("://", "HC_", "KEY", "WORK", "localhost", "evil", "api.", "googleapis", "/v1", ":8000",
                      "11434", FAKE_KEY, "fake-", "llama3", "127.0.0.1", "8080", "xn--",
                      chr(0x430)):  # fmt: skip
        assert forbidden not in labels, forbidden


@pytest.mark.parametrize(("text", "golden", "hosts"), GOLDENS)
def test_destinations_are_bare_hosts(tmp_path: Path, text: str, golden: str, hosts: tuple[str, ...]) -> None:
    for host in Router(load(tmp_path, text), clock=FakeClock()).destinations():
        assert "/" not in host and ":" not in host and "HC_" not in host and "@" not in host
        assert host.isascii()


def test_https_localhost_is_local_and_lookalike_is_cloud(tmp_path: Path) -> None:
    """Rev 2 item 5: local means exactly check_base_url's local flag."""
    local = load(tmp_path, LOCAL_PLANNER_ONLY).route("planner")
    cloud = load(tmp_path, ALL_CLOUD_CUSTOM).route("planner")
    assert local is not None and local.local and local.host == "localhost"
    assert cloud is not None and not cloud.local and cloud.host == "localhost.evil.com"


def test_route_local_for_on_device(tmp_path: Path) -> None:
    stt = load(tmp_path, LOCAL_PLANNER_ONLY).route("stt")
    assert stt is not None and stt.local and stt.host is None
