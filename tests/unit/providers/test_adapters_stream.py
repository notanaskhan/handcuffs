"""F085 rev 2 shared item 3: HTTP status, content type and encoding, transport errors, limits and the
deadline, run against every HTTP adapter through the shared stream core (`providers/http_stream.py`)."""

import asyncio
import gzip
import itertools
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from unit.providers.adapter_helpers import ADAPTERS, IDS, Adapter, AdapterEnv, assert_clean, echo_body, logged
from unit.providers.compat_helpers import SSE_TYPE, Body, Server, collect, failure, request, stream_server

pytestmark = pytest.mark.parametrize("adapter", ADAPTERS, ids=IDS)


def errors(env: AdapterEnv, server: Server) -> list[BaseException]:
    got = []
    for wrap in (False, True):
        provider = env.provider(server)
        gen = env.run(provider) if wrap else provider.stream(request())
        got.append(asyncio.run(failure(gen))[1])
    return got


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 502])
def test_non_200_never_echoes_the_body(
    tmp_path: Path, monkeypatch: Any, adapter: Adapter, status: int
) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    body = echo_body(adapter.key)
    for err in errors(env, stream_server(Body([body]), status=status, ctype="application/json")):
        assert str(err) == f"HTTP {status}"
        assert_clean(err, adapter.key, "Invalid", "weird_type")
        log = logged(err, body.decode())  # F087: even a caller that logs the raw body leaks no key
        assert f"HTTP {status}" in log and "Traceback" in log
        for secret in (adapter.key, "FAKE0000", "notarealkey"):
            assert secret not in log, secret


def test_error_body_read_at_most_4_kib(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    body = Body(itertools.repeat(b"x" * 1024, 100))
    err = asyncio.run(failure(env.provider(stream_server(body, status=503)).stream(request())))[1]
    assert str(err) == "HTTP 503" and body.pulled <= 5 and body.closed
    assert_clean(err)


@pytest.mark.parametrize("status", [400, 429, 500, 529])
@pytest.mark.parametrize("nested", [b"[" * 4096, b'{"error": ' + b"[" * 4086, b"[" * 2048 + b"]" * 2048])
def test_deeply_nested_error_body(tmp_path: Path, monkeypatch: Any, adapter: Adapter, status: int,
                                  nested: bytes) -> None:  # fmt: skip
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    for err in errors(env, stream_server(Body([nested]), status=status, ctype="application/json")):
        assert str(err) == f"HTTP {status}"
        assert_clean(err)


def test_recursion_error_while_decoding(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    """This Python's json C scanner doesn't recurse on deep nesting, but another runtime's may: a
    RecursionError while decoding still gives `HTTP <status>`, and mid-stream a fixed malformed-JSON error."""
    env = AdapterEnv(tmp_path, monkeypatch, adapter)

    def deep(*_args: object, **_kw: object) -> object:
        raise RecursionError(f"maximum recursion depth exceeded {adapter.key}")

    monkeypatch.setattr(json, "loads", deep)
    body = json.dumps({"error": {"type": "overloaded_error", "code": 529}}).encode()
    for err in errors(env, stream_server(Body([body]), status=529, ctype="application/json")):
        assert str(err) == "HTTP 529"
        assert_clean(err, "recursion")
    named = b"event: message_start\n" if adapter.name == "anthropic" else b""
    for err in errors(env, stream_server(Body([named + b"data: [[[1]]]\n\n", adapter.end]))):
        assert str(err) == "malformed JSON in stream"
        assert_clean(err, "recursion")


@pytest.mark.parametrize("ctype", ["application/json", "text/html", "text/plain", ""])
def test_200_without_event_stream(tmp_path: Path, monkeypatch: Any, adapter: Adapter, ctype: str) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    for err in errors(env, stream_server(Body([adapter.ok_body]), ctype=ctype)):
        assert str(err) == "unexpected content type"
        assert_clean(err, adapter.key)


@pytest.mark.parametrize(("status", "ctype"), [(200, SSE_TYPE), (401, "application/json")])
@pytest.mark.parametrize("encoding", ["gzip", "deflate", "identity, gzip", "br", "zstd"])
def test_compressed_bodies_are_refused_unread(tmp_path: Path, monkeypatch: Any, adapter: Adapter,
                                              status: int, ctype: str, encoding: str) -> None:  # fmt: skip
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    body = Body([gzip.compress(adapter.ok_body)])
    server = stream_server(body, status=status, ctype=ctype, headers={"content-encoding": encoding})
    err = asyncio.run(failure(env.provider(server).stream(request())))[1]
    assert str(err) == "unexpected content encoding" and body.pulled == 0 and body.closed
    assert_clean(err, adapter.key)


@pytest.mark.parametrize(("exc", "message"), [
    (httpx.ConnectError, "connect failed"), (httpx.ConnectTimeout, "timed out"),
    (httpx.ReadTimeout, "timed out"),
    (httpx.RemoteProtocolError, "protocol error"), (httpx.ReadError, "network error"),
    (httpx.ProxyError, "proxy error"), (httpx.UnsupportedProtocol, "request failed"),
    (RuntimeError, "provider request failed"),
])  # fmt: skip
def test_transport_errors_map_by_class(tmp_path: Path, monkeypatch: Any, adapter: Adapter,
                                       exc: type[Exception], message: str) -> None:  # fmt: skip
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    text = f"failed at https://api.example.test{adapter.endpoint} with key {adapter.key}"

    def boom(req: httpx.Request) -> httpx.Response:
        raise exc(text, request=req) if issubclass(exc, httpx.RequestError) else exc(text)

    for err in errors(env, Server(boom)):
        assert str(err) == message
        assert_clean(err, adapter.key, "api.example.test", "failed at")


def test_transport_error_mid_body(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    body = Body([adapter.prefix + adapter.text("tap")], fail=httpx.ReadError(f"reset {adapter.key}"))
    got, err = asyncio.run(failure(env.run(env.provider(stream_server(body)))))
    assert [c.text for c in got] == ["tap"] and str(err) == "network error"
    assert_clean(err, adapter.key, "reset")


def test_every_byte_split_gives_the_same_chunks(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    data = adapter.ok_body
    for cut in range(len(data) + 1):
        server = stream_server(Body([data[:cut], data[cut:]]))
        got = asyncio.run(collect(env.provider(server).stream(request())))
        assert [c.text for c in got] == adapter.ok_texts, cut
    server = stream_server(Body([data[i : i + 1] for i in range(len(data))]))
    assert [c.text for c in asyncio.run(collect(env.provider(server).stream(request())))] == adapter.ok_texts


def test_event_cap_per_feed(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    fine = adapter.prefix + adapter.filler * (999 - bool(adapter.prefix))
    got = asyncio.run(collect(env.provider(stream_server(Body([fine, adapter.end]))).stream(request())))
    assert [c.text for c in got if c.text] == []
    flood = adapter.prefix + adapter.filler * 1001
    for err in errors(env, stream_server(Body([flood, adapter.end]))):
        assert str(err) == "too many events in one read"
        assert_clean(err)


def test_total_deadline_despite_keep_alives(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    pieces = itertools.chain([adapter.prefix + adapter.text("tap")], itertools.repeat(adapter.filler))
    body = Body(pieces, before=env.tick(1000))
    got, err = asyncio.run(failure(env.run(env.provider(stream_server(body), total_s=120))))
    assert [c.text for c in got] == ["tap"] and str(err) == "turn took longer than the total deadline"
    assert 120 <= body.pulled <= 122 and body.closed
    assert env.spans()[-1]["outcome"] == "error"
    assert_clean(err)


def test_stream_cut_without_a_clean_end(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    for pieces in ([], [adapter.prefix + adapter.text("tap")]):
        for err in errors(env, stream_server(Body(pieces))):
            assert str(err) == "stream ended early"
            assert_clean(err)


def test_happy_path_spans(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    body = Body([adapter.ok_body])
    got = asyncio.run(collect(env.run(env.provider(stream_server(body)))))
    assert [c.text for c in got] == adapter.ok_texts and [c.seq for c in got] == list(range(len(got)))
    spans = env.spans()
    assert [s["span"] for s in spans] == ["ttft", "inference"] and spans[1]["outcome"] == "ok"
    assert spans[0]["provider"] == adapter.name and body.closed


def test_eof_inside_an_event_is_never_a_clean_end(tmp_path: Path, monkeypatch: Any, adapter: Adapter) -> None:
    """The core refuses a stream cut inside an event before the adapter's own end rule (F086)."""
    env = AdapterEnv(tmp_path, monkeypatch, adapter)
    for tail in (b"data: {", b"data: {}\n", b": keep-alive"):
        for err in errors(env, stream_server(Body([adapter.prefix + adapter.text("tap"), tail]))):
            assert str(err) == "stream ended early"
