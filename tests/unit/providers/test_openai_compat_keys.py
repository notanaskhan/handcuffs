"""F084: base URL and API key rules. Every refusal happens before a request is sent."""

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.providers.base import ProviderError
from hc.providers.http_common import check_base_url, check_key_env, new_client
from hc.providers.openai_compat import OpenAICompatConfig
from unit.providers.compat_helpers import (
    ENV,
    FAKE_KEY,
    HTTPS,
    LOCAL,
    Body,
    Env,
    collect,
    failure,
    request,
    sse,
    stream_server,
)
from unit.providers.test_openai_compat_errors import assert_clean


def ok_server() -> Any:
    return stream_server(Body([sse("openai_done.txt")]))


@pytest.mark.parametrize("url", [
    "http://example.com/v1", "http://localhost.evil.com", "http://127.0.0.1.nip.io", "http://user:pw@localhost",
    "https://user@api.example.test", "ftp://localhost/v1", "https://h/?x=1", "https://h/v1#frag",
    "http://0.0.0.0:8000", "http://127.0.0.2", "http://[::ffff:127.0.0.1]", "http://localhost./v1",
    "https:///v1", "localhost:1234", "", "ws://localhost",
])  # fmt: skip
def test_refused_urls(url: str) -> None:
    with pytest.raises(ProviderError) as info:
        OpenAICompatConfig(base_url=url, key_env=ENV, name="openai")
    assert "pw" not in str(info.value) and str(info.value).startswith("base URL")


@pytest.mark.parametrize(("url", "local"), [
    ("http://localhost:11434/v1", True), ("http://LOCALHOST:1234/v1", True), ("http://127.0.0.1:1234", True),
    ("http://[::1]:8000/v1", True), ("https://localhost/v1", True), ("https://api.example.test/v1", False),
    ("https://openrouter.example.test/api/v1/", False),
])  # fmt: skip
def test_accepted_urls(url: str, local: bool) -> None:
    assert check_base_url(url)[1] is local


def test_refused_url_sends_nothing(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = ok_server()
    with pytest.raises(ProviderError):
        env.provider(server, base_url="http://localhost.evil.com/v1")
    assert server.requests == []


@pytest.mark.parametrize("name", ["OPENAI_API_KEY", "HC_", "hc_openai", "HC_OPENAI-KEY", "HC_" + "A" * 61,
                                  "HC_KEY\n", 5])  # fmt: skip
def test_bad_key_env_names(name: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        check_key_env(name)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [None, "", "   ", "\t"])
def test_missing_key_names_only_the_variable(tmp_path: Path, monkeypatch: Any, value: str | None) -> None:
    env = Env(tmp_path, monkeypatch, key=value)
    server = ok_server()
    _, err = asyncio.run(failure(env.provider(server).stream(request())))
    assert str(err) == f"API key missing (set {ENV})"
    assert server.requests == []
    assert_clean(err)


@pytest.mark.parametrize("value", [FAKE_KEY + "\r\nX-Evil: 1", FAKE_KEY + "\n", "sk-test-FAKE\x01abc",
                                   "sk-test-FAKE\x7fabc", "sk-test-FAKÉ", "sk-test FAKE"])  # fmt: skip
def test_bad_key_characters_refused_before_any_request(tmp_path: Path, monkeypatch: Any, value: str) -> None:
    env = Env(tmp_path, monkeypatch, key=value)
    server = ok_server()
    for err in [asyncio.run(failure(env.provider(server).stream(request())))[1],
                asyncio.run(failure(env.run(env.provider(server))))[1]]:  # fmt: skip
        assert str(err) == f"API key in {ENV} has invalid characters"
        assert_clean(err, "FAKE")
    assert server.requests == []


def test_key_surrounding_whitespace_is_trimmed(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch, key=f"  {FAKE_KEY} ")
    server = ok_server()
    asyncio.run(collect(env.provider(server).stream(request())))
    assert server.requests[0].headers["authorization"] == f"Bearer {FAKE_KEY}"


def test_key_is_read_at_call_time(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch, key=None)
    server = ok_server()
    provider = env.provider(server)
    monkeypatch.setenv(ENV, FAKE_KEY)
    asyncio.run(collect(provider.stream(request())))
    assert server.requests[0].headers["authorization"] == f"Bearer {FAKE_KEY}"


def test_local_url_without_key_sends_no_authorization(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch, key=None)
    server = ok_server()
    got = asyncio.run(collect(env.run(env.provider(server, base_url=LOCAL, name="ollama"))))
    assert [c.text for c in got] == ["tap ", "the blue button"]
    assert "authorization" not in server.requests[0].headers


def test_local_url_with_key_does_not_send_it_by_default(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = ok_server()
    asyncio.run(collect(env.provider(server, base_url=LOCAL, name="ollama").stream(request())))
    assert "authorization" not in server.requests[0].headers
    server2 = ok_server()
    provider = env.provider(server2, base_url=LOCAL, name="vllm", send_key_locally=True)
    asyncio.run(collect(provider.stream(request())))
    assert server2.requests[0].headers["authorization"] == f"Bearer {FAKE_KEY}"


def test_local_url_with_bad_key_characters_and_send_locally(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch, key="bad\nkey")
    server = ok_server()
    provider = env.provider(server, base_url=LOCAL, name="lmstudio", send_key_locally=True)
    err = asyncio.run(failure(provider.stream(request())))[1]
    assert str(err) == f"API key in {ENV} has invalid characters" and server.requests == []


def test_https_sends_bearer(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = ok_server()
    asyncio.run(collect(env.provider(server, base_url=HTTPS).stream(request())))
    assert server.requests[0].headers["authorization"] == f"Bearer {FAKE_KEY}"
    assert server.requests[0].url.scheme == "https"


def test_new_client_settings() -> None:
    config = OpenAICompatConfig(base_url=HTTPS, key_env=ENV, name="openai", connect_s=3, read_s=20)
    client = new_client(config.connect_s, config.read_s)
    try:
        assert client.follow_redirects is False and client.trust_env is False
        assert client.timeout == httpx.Timeout(20, connect=3, pool=2.0)  # F090 rev 2.1: explicit pool
    finally:
        asyncio.run(client.aclose())


def test_offline_guard_is_on() -> None:
    import socket

    from offline_guard import OfflineError

    with pytest.raises(OfflineError):
        socket.create_connection(("127.0.0.1", 9))
