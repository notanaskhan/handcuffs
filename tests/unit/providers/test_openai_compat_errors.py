"""F084: adapter errors (HTTP status, stream shape, limits, deadline, transport) never leak keys or bodies."""

import asyncio
import itertools
import json
import traceback
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.providers.base import ProviderError
from hc.providers.openai_compat import OpenAICompatConfig
from unit.providers.adapter_helpers import logged
from unit.providers.compat_helpers import (
    DONE,
    FAKE_KEY,
    HTTPS,
    SSE_TYPE,
    Body,
    Env,
    Server,
    collect,
    delta,
    event,
    failure,
    request,
    sse,
    stream_server,
)


def assert_clean(err: BaseException, *secrets: str) -> None:
    """The error and everything reachable from it is free of the key and the given upstream text."""
    assert isinstance(err, ProviderError)
    assert err.__cause__ is None and err.__context__ is None
    with_locals = traceback.TracebackException.from_exception(err, capture_locals=True)
    texts = [str(err), repr(err), repr(err.args), "".join(traceback.format_exception(err)),
             "".join(with_locals.format())]  # fmt: skip
    for text in texts:
        for secret in (FAKE_KEY, "sk-", *secrets):
            assert secret not in text


def run_both(env: Env, server: Server, **cfg: Any) -> list[BaseException]:
    """The error straight from the adapter and through stream_turn, both checked."""
    errors = []
    for wrap in (False, True):
        provider = env.provider(server, **cfg)
        gen = env.run(provider) if wrap else provider.stream(request())
        errors.append(asyncio.run(failure(gen))[1])
    return errors


def json_error(status: int, error: object, ctype: str = "application/json") -> Server:
    body = Body([json.dumps({"error": error}).encode()])
    return stream_server(body, status=status, ctype=ctype)


def test_http_401_with_a_key_in_the_body(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    message = (f"Incorrect API key provided: {FAKE_KEY}; Authorization: Bearer {FAKE_KEY}; "
               f"GET /v1/models?key={FAKE_KEY}")  # fmt: skip
    server = json_error(401, {"message": message, "code": "invalid_api_key"})
    for err in run_both(env, server):
        assert str(err) == "HTTP 401"
        assert_clean(err, "Incorrect", "invalid_api_key")
        log = logged(err, message)  # F087: the log output, even with the raw upstream text, holds no key
        assert "HTTP 401" in log and FAKE_KEY not in log and "notarealkey" not in log


def test_http_status_with_int_code(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    for err in run_both(env, json_error(429, {"code": 429, "message": "Rate limited upstream"})):
        assert str(err) == "HTTP 429 (code 429)"
        assert_clean(err, "Rate limited")
    for code in (True, "429", 4.0, None):
        err = run_both(env, json_error(500, {"code": code, "message": "x"}))[0]
        assert str(err) == "HTTP 500"


def test_error_body_is_read_at_most_4_kib(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    body = Body(itertools.repeat(b"x" * 1024, 100))
    err = asyncio.run(failure(env.provider(stream_server(body, status=503)).stream(request())))[1]
    assert str(err) == "HTTP 503" and body.pulled <= 5 and body.closed


def test_redirect_is_not_followed(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    redirect = {"location": "https://elsewhere.example.test/steal"}
    server = stream_server(Body([b""]), status=302, ctype="text/html", headers=redirect)
    err = asyncio.run(failure(env.provider(server).stream(request())))[1]
    assert str(err) == "HTTP 302" and len(server.requests) == 1
    with pytest.raises(ValueError, match="redirects"):  # F090: a redirect-following client is refused
        env.provider(server, client=server.client(follow_redirects=True))
    injected = server.client()
    provider = env.provider(server, client=injected)
    injected.follow_redirects = True  # a caller's client, changed later, still can't make the adapter follow
    err = asyncio.run(failure(provider.stream(request())))[1]
    assert str(err) == "HTTP 302" and len(server.requests) == 2


def test_200_without_event_stream_type(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    for ctype in ("application/json", "text/html", "text/plain"):
        err = run_both(env, stream_server(Body([sse("openai_done.txt")]), ctype=ctype))[0]
        assert str(err) == "unexpected content type"
    server = stream_server(Body([sse("openai_done.txt")]), ctype="Text/Event-Stream")
    got = asyncio.run(collect(env.provider(server).stream(request())))
    assert len(got) == 2


@pytest.mark.parametrize(("pieces", "message"), [
    ([b"data: {not json\n\n"], "malformed JSON in stream"),
    ([b"data: [1, 2]\n\n"], "unexpected stream shape"),
    ([event({"object": "chat.completion.chunk"})], "unexpected stream shape"),
    ([event({"choices": {}})], "unexpected stream shape"),
    ([event({"choices": ["x"]})], "unexpected stream shape"),
    ([event({"choices": [{"delta": "x"}]})], "unexpected stream shape"),
    ([event({"choices": [{"delta": {"content": 5}}]})], "unexpected stream shape"),
    ([b"event: error\n" + delta("x")], "unexpected event type"),
    ([b"event: ping\n" + delta("x")], "unexpected event type"),
    ([delta("tap")], "stream ended early"),
    ([], "stream ended early"),
    ([b"\xff\xfe\n\n"], "event stream is not valid UTF-8"),
])  # fmt: skip
def test_stream_errors(tmp_path: Path, monkeypatch: Any, pieces: list[bytes], message: str) -> None:
    env = Env(tmp_path, monkeypatch)
    for err in run_both(env, stream_server(Body(pieces))):
        assert str(err) == message
        assert_clean(err)


def test_fixture_without_done_ends_early(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    got, err = asyncio.run(failure(env.provider(stream_server(Body([sse("openai_no_done.txt")])))
                                   .stream(request())))  # fmt: skip
    assert [c.text for c in got] == ["scroll down"] and str(err) == "stream ended early"


def test_openrouter_mid_stream_error_golden(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([sse("openrouter_error.txt")]))
    got, err = asyncio.run(failure(env.run(env.provider(server, name="openrouter"))))
    assert [c.text for c in got] == ["press return"]
    assert str(err) == "provider reported an error mid-stream (code 502)"
    assert_clean(err, "disconnected", "FakeUpstream")
    assert env.spans()[-1]["outcome"] == "error"


@pytest.mark.parametrize("code", ["server_error", None, True, 1.5])
def test_mid_stream_error_without_int_code(tmp_path: Path, monkeypatch: Any, code: object) -> None:
    env = Env(tmp_path, monkeypatch)
    piece = event({"error": {"code": code, "message": f"upstream said {FAKE_KEY}"}, "choices": []})
    for err in run_both(env, stream_server(Body([piece]))):
        assert str(err) == "provider reported an error mid-stream"
        assert_clean(err, "upstream said")


def test_more_than_1000_events_in_one_feed(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    ok = event({"choices": []})
    got = asyncio.run(collect(env.provider(stream_server(Body([ok * 999 + DONE]))).stream(request())))
    assert got == []
    err = run_both(env, stream_server(Body([ok * 1001 + DONE])))[0]
    assert str(err) == "too many events in one read"


def test_total_deadline_despite_keep_alives(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    body = Body(itertools.chain([delta("tap")], itertools.repeat(b": keep-alive\n\n")), before=env.tick(1000))
    server = stream_server(body)
    got, err = asyncio.run(failure(env.run(env.provider(server, total_s=120))))
    assert [c.text for c in got] == ["tap"] and str(err) == "turn took longer than the total deadline"
    assert 120 <= body.pulled <= 122 and body.closed
    assert env.spans()[-1]["outcome"] == "error"


@pytest.mark.parametrize(("exc", "message"), [
    (httpx.ConnectError, "connect failed"),
    (httpx.ConnectTimeout, "timed out"),
    (httpx.ReadTimeout, "timed out"),
    (httpx.PoolTimeout, "timed out"),
    (httpx.RemoteProtocolError, "protocol error"),
    (httpx.LocalProtocolError, "protocol error"),
    (httpx.ReadError, "network error"),
    (httpx.WriteError, "network error"),
    (httpx.ProxyError, "proxy error"),
    (httpx.DecodingError, "decoding error"),
    (httpx.UnsupportedProtocol, "request failed"),
])  # fmt: skip
def test_transport_errors_map_to_fixed_messages(tmp_path: Path, monkeypatch: Any, exc: type[Exception],
                                                message: str) -> None:  # fmt: skip
    env = Env(tmp_path, monkeypatch)
    text = f"failed at {HTTPS}/chat/completions with Authorization: Bearer {FAKE_KEY}"

    def boom(req: httpx.Request) -> httpx.Response:
        raise exc(text, request=req) if exc is not httpx.DecodingError else exc(text)

    for err in run_both(env, Server(boom)):
        assert str(err) == message
        assert_clean(err, "api.example.test", "failed at")


def test_transport_error_mid_body(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    body = Body([delta("tap")], fail=httpx.ReadError(f"reset {FAKE_KEY}"))
    got, err = asyncio.run(failure(env.run(env.provider(stream_server(body)))))
    assert [c.text for c in got] == ["tap"] and str(err) == "network error"
    assert_clean(err, "reset")


def test_unexpected_exception_is_a_fixed_message(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)

    def boom(req: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"weird {FAKE_KEY}")

    for err in run_both(env, Server(boom)):
        assert str(err) == "provider request failed"
        assert_clean(err, "weird")


def test_config_has_no_key_and_repr_is_clean(monkeypatch: Any) -> None:
    monkeypatch.setenv("HC_TEST_OPENAI_KEY", FAKE_KEY)
    config = OpenAICompatConfig(base_url=HTTPS, key_env="HC_TEST_OPENAI_KEY", name="openai")
    assert FAKE_KEY not in repr(config)
    assert SSE_TYPE.startswith("text/event-stream")
