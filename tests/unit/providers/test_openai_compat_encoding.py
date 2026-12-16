"""F084 (evaluator fix): a compressed body is refused before any byte is read, so a decompression bomb
can't get past the parser limits. Accept-Encoding: identity is only a request; servers may ignore it."""

import asyncio
import gzip
import tracemalloc
import zlib
from pathlib import Path
from typing import Any

import pytest

from unit.providers.compat_helpers import SSE_TYPE, Body, Env, collect, failure, request, sse, stream_server
from unit.providers.test_openai_compat_errors import assert_clean

_PLAIN = b"data: " + b"a" * (32 << 20)  # 32 MiB once inflated
_BOMBS = {"gzip": gzip.compress(_PLAIN, compresslevel=9), "deflate": zlib.compress(_PLAIN, 9)}


def _pieces(data: bytes) -> list[bytes]:
    return [data[i : i + 4096] for i in range(0, len(data), 4096)]


@pytest.mark.parametrize(("status", "ctype"), [(200, SSE_TYPE), (401, "application/json")])
@pytest.mark.parametrize(("encoding", "bomb"), [
    ("gzip", "gzip"), ("GZIP", "gzip"), ("deflate", "deflate"), ("identity, gzip", "gzip"),
    ("gzip, identity", "gzip"), ("br", "gzip"), ("zstd", "gzip"), ("x-unknown", "gzip"),
])  # fmt: skip
def test_compressed_bodies_are_refused_unread(tmp_path: Path, monkeypatch: Any, status: int, ctype: str,
                                              encoding: str, bomb: str) -> None:  # fmt: skip
    env = Env(tmp_path, monkeypatch)
    for wrap in (False, True):
        body = Body(_pieces(_BOMBS[bomb]))
        server = stream_server(body, status=status, ctype=ctype, headers={"content-encoding": encoding})
        provider = env.provider(server)
        gen = env.run(provider) if wrap else provider.stream(request())
        tracemalloc.start()
        try:
            _, err = asyncio.run(failure(gen))
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert str(err) == "unexpected content encoding"
        assert_clean(err)
        assert peak < 8 << 20
        assert body.pulled == 0 and body.closed


@pytest.mark.parametrize("encoding", ["identity", "", "Identity", " identity "])
def test_identity_encoding_is_accepted(tmp_path: Path, monkeypatch: Any, encoding: str) -> None:
    env = Env(tmp_path, monkeypatch)
    server = stream_server(Body([sse("openai_done.txt")]), headers={"content-encoding": encoding})
    assert len(asyncio.run(collect(env.provider(server).stream(request())))) == 2


def test_identity_error_body_still_gives_the_status(tmp_path: Path, monkeypatch: Any) -> None:
    env = Env(tmp_path, monkeypatch)
    body = Body([b'{"error": {"code": 429}}'])
    server = stream_server(
        body, status=429, ctype="application/json", headers={"content-encoding": "identity"}
    )
    assert str(asyncio.run(failure(env.provider(server).stream(request())))[1]) == "HTTP 429 (code 429)"
