"""F085 rev 2 shared item 3: the URL, key, redirect and client rules, run against every HTTP adapter.
Every refusal happens before a request is sent; every error is fresh and free of the key."""

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.providers.base import ProviderError
from unit.providers.adapter_helpers import ADAPTERS, IDS, LOCAL, Adapter, AdapterEnv, assert_clean
from unit.providers.compat_helpers import Body, Server, collect, failure, request, stream_server

pytestmark = pytest.mark.parametrize("adapter", ADAPTERS, ids=IDS)


def ok_server(adapter: Adapter) -> Server:
    return stream_server(Body([adapter.ok_body]))


def errors(env: AdapterEnv, server: Server, **cfg: Any) -> list[BaseException]:
    """The error straight from the adapter and through stream_turn."""
    got = []
    for wrap in (False, True):
        provider = env.provider(server, **cfg)
        gen = env.run(provider) if wrap else provider.stream(request())
        got.append(asyncio.run(failure(gen))[1])
    return got


@pytest.mark.parametrize("url", [
    "http://example.com", "http://localhost.evil.com", "http://127.0.0.1.nip.io", "http://user:pw@localhost",
    "https://user@api.example.test", "https://h/?x=1", "https://h/v1#frag", "ftp://localhost",
    "http://localhost./v1", "",
])  # fmt: skip
def test_refused_urls_send_nothing(tmp_path: Path, monkeypatch: Any, adapter: Adapter, url: str) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    server = ok_server(adapter)
    with pytest.raises(ProviderError) as info:
        env.provider(server, base_url=url)
    assert str(info.value).startswith("base URL") and "pw" not in str(info.value)
    assert server.requests == []


@pytest.mark.parametrize("key_env", ["OPENAI_API_KEY", "HC_", "hc_key", "HC_KEY-1", "HC_KEY\n"])
def test_bad_key_env_is_refused(tmp_path: Path, monkeypatch: Any, adapter: Adapter, key_env: str) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    with pytest.raises(ValueError, match="key_env"):
        adapter.build("https://api.example.test", key_env, env.clock, None)


@pytest.mark.parametrize("value", [None, "", "   ", "\t"])
def test_missing_or_blank_key(tmp_path: Path, monkeypatch: Any, adapter: Adapter, value: str | None) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter, key=value)
    server = ok_server(adapter)
    for err in errors(env, server):  # straight from the adapter and through stream_turn's scrubber
        assert str(err) == f"API key missing (set {adapter.env_var})"
        assert_clean(err, adapter.key)
    assert server.requests == []


@pytest.mark.parametrize("suffix", ["\r\nX-Evil: 1", "\n", "\x01x", "\x7fx", "É", " x"])
def test_bad_key_characters(tmp_path: Path, monkeypatch: Any, adapter: Adapter, suffix: str) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter, key=adapter.key + suffix)
    server = ok_server(adapter)
    for err in errors(env, server):
        assert str(err) == f"API key in {adapter.env_var} has invalid characters"
        assert_clean(err, adapter.key, "FAKE")
    assert server.requests == []


def test_key_sent_over_https_read_at_call_time(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter, key=None)
    server = ok_server(adapter)
    provider = env.provider(server)
    monkeypatch.setenv(adapter.env_var, f"  {adapter.key} ")
    got = asyncio.run(collect(env.run(provider)))
    assert [c.text for c in got] == adapter.ok_texts
    req = server.requests[0]
    assert adapter.sent_key(req) == adapter.key
    assert adapter.key not in str(req.url) and req.url.path == adapter.endpoint
    assert req.headers["accept-encoding"] == "identity" and req.headers["accept"] == "text/event-stream"


def test_local_url_gets_no_key_unless_opted_in(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    server = ok_server(adapter)
    asyncio.run(collect(env.provider(server, base_url=LOCAL).stream(request())))
    assert adapter.sent_key(server.requests[0]) is None
    server2 = ok_server(adapter)
    asyncio.run(collect(env.provider(server2, base_url=LOCAL, send_key_locally=True).stream(request())))
    assert adapter.sent_key(server2.requests[0]) == adapter.key
    env_none = AdapterEnv(tmp_path, monkeypatch, adapter, key=None)
    server3 = ok_server(adapter)
    got = asyncio.run(collect(env_none.provider(server3, base_url=LOCAL).stream(request())))
    assert [c.text for c in got] == adapter.ok_texts


def test_send_key_locally_must_be_bool(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    with pytest.raises(TypeError):
        env.provider(None, send_key_locally=1)


def test_redirect_is_not_followed_even_by_an_injected_client(tmp_path: Path, monkeypatch: Any,
                                                             adapter: Adapter) -> None:  # fmt: skip
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    redirect = {"location": "https://elsewhere.example.test/steal"}
    server = stream_server(Body([b""]), status=307, ctype="text/html", headers=redirect)
    err = asyncio.run(failure(env.provider(server).stream(request())))[1]
    assert str(err) == "HTTP 307" and len(server.requests) == 1
    assert_clean(err)
    with pytest.raises(ValueError, match="redirects"):  # F090: a redirect-following client is refused
        env.provider(server, client=server.client(follow_redirects=True))
    injected = server.client()
    provider = env.provider(server, client=injected)
    injected.follow_redirects = True  # changed after it was accepted: the request still doesn't follow
    err = asyncio.run(failure(provider.stream(request())))[1]
    assert str(err) == "HTTP 307" and len(server.requests) == 2
    assert_clean(err)
    assert not injected.is_closed


def test_injected_client_is_never_closed(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    server = ok_server(adapter)
    client = server.client()
    asyncio.run(collect(env.run(env.provider(server, client=client))))
    assert not client.is_closed
    bad = stream_server(Body([b"data: nope\n\n"]))
    client2 = bad.client()
    asyncio.run(failure(env.run(env.provider(bad, client=client2))))
    assert not client2.is_closed


def test_adapter_client_is_closed_on_end_and_on_cancel(tmp_path: Path, monkeypatch: Any,
                                                       adapter: Adapter) -> None:  # fmt: skip
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    made: list[httpx.AsyncClient] = []
    bodies = [Body([adapter.ok_body]), Body([adapter.prefix + adapter.text("tap")], stall=True)]

    def fake_new_client(connect_s: float, read_s: float) -> httpx.AsyncClient:
        made.append(stream_server(bodies[len(made)]).client(follow_redirects=False, trust_env=False))
        return made[-1]

    monkeypatch.setattr(f"{adapter.module}.new_client", fake_new_client)
    provider = adapter.build("https://api.example.test", adapter.env_var, env.clock, None)
    asyncio.run(collect(env.run(provider)))
    assert made[0].is_closed

    async def cancel() -> None:
        task = asyncio.ensure_future(collect(provider.stream(request())))
        while bodies[1].pulled == 0:
            await asyncio.sleep(0)
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel())
    assert made[1].is_closed and bodies[1].closed


def test_cancellation_through_stream_turn_closes_the_response(tmp_path: Path, monkeypatch: Any,
                                                              adapter: Adapter) -> None:  # fmt: skip
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    body = Body([adapter.prefix + adapter.text("tap"), adapter.text(" more")], stall=True)

    async def main() -> None:
        gen = env.run(env.provider(stream_server(body)))
        assert (await anext(gen)).text == "tap"
        await gen.aclose()

    asyncio.run(main())
    assert body.closed and env.spans()[-1]["outcome"] == "cancelled"


def test_only_providers_import_httpx(adapter: Adapter) -> None:
    brain = Path(__file__).resolve().parents[3] / "brain" / "hc"
    for path in brain.rglob("*.py"):
        if "providers" in path.relative_to(brain).parts[:1]:
            continue
        assert "httpx" not in path.read_text(), path
