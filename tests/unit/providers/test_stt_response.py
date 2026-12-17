"""F095 feature step 1 (transcript JSON -> final text) and contract section 2: strict response parsing,
hostile
responses, normalisation. Every failure is a fixed message with no body text and no chained exception."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.providers import stt_parse
from hc.providers.base import ProviderError
from unit.providers.compat_helpers import Body, Server
from unit.providers.stt_helpers import SttEnv, body_reply, reply, stt_request

SECRET_TEXT = "SECRETBODYTEXT"


def failure(tmp: Path, monkeypatch: pytest.MonkeyPatch, server: Any) -> ProviderError:
    env = SttEnv(tmp, monkeypatch)
    with pytest.raises(ProviderError) as info:
        asyncio.run(env.stt(server).transcribe(stt_request()))
    err = info.value
    assert err.__cause__ is None and err.__context__ is None
    for shown in (str(err), repr(err), *map(str, err.args)):
        assert SECRET_TEXT not in shown and "PCMMARK" not in shown
    return err


@pytest.mark.parametrize("obj", [
    {"text": " Open Safari.", "usage": {"type": "duration", "seconds": 2}},
    {"text": "Open Safari.",
     "usage": {"type": "tokens", "input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
     "logprobs": [{"token": "Open", "logprob": -0.1, "bytes": [79]}]},
    {"text": " Open Safari.\n"},
    {"text": "Open Safari.", "language": "en", "duration": 1.5, "segments": "ignored", "languages": None},
])  # fmt: skip
def test_transcript_json_gives_the_final_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, obj: Any
) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    result = asyncio.run(env.stt(reply(obj)).transcribe(stt_request(1500)))
    assert (result.text, result.audio_ms) == ("Open Safari.", 1500)
    assert repr(result) == "SttResult(12 chars, 1500 ms)"


def test_charset_parameter_is_allowed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    server = reply({"text": "ok"}, ctype="application/json; charset=utf-8")
    assert asyncio.run(env.stt(server).transcribe(stt_request())).text == "ok"


@pytest.mark.parametrize(("status", "obj", "message"), [
    (401, {"error": {"message": SECRET_TEXT, "type": "invalid_request_error", "code": None}}, "HTTP 401"),
    (404, {"error": SECRET_TEXT}, "HTTP 404"),
    (413, {"error": {"message": SECRET_TEXT}}, "HTTP 413"),
    (429, {"error": {"message": SECRET_TEXT, "code": 429}}, "HTTP 429 (code 429)"),
    (400, {"error": f"no 'file' field in the request {SECRET_TEXT}"}, "HTTP 400"),
    (500, {"error": SECRET_TEXT}, "HTTP 500"),
])  # fmt: skip
def test_error_statuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int, obj: Any,
                        message: str) -> None:  # fmt: skip
    assert str(failure(tmp_path, monkeypatch, reply(obj, status=status))) == message


@pytest.mark.parametrize(("server_args", "message"), [
    ({"raw": f"<p>{SECRET_TEXT}</p>".encode(), "ctype": "text/html; charset=utf-8"},
     "unexpected content type"),
    ({"raw": SECRET_TEXT.encode(), "ctype": "text/plain"}, "unexpected content type"),
    ({"raw": b"", "ctype": ""}, "unexpected content type"),
    ({"raw": b"\xff\xfe" + SECRET_TEXT.encode()}, "malformed JSON in response"),
    ({"raw": SECRET_TEXT.encode()}, "malformed JSON in response"),
    ({"raw": b""}, "malformed JSON in response"),
    ({"raw": b'{"text": "a", "text": "b"}'}, "malformed JSON in response"),
    ({"raw": b'{"text": "a", "x": NaN}'}, "malformed JSON in response"),
    ({"raw": b'{"text": "a", "x": Infinity}'}, "malformed JSON in response"),
    ({"raw": b'{"text": "a", "x": ' + b"9" * 5000 + b"}"}, "malformed JSON in response"),
    # Nesting deep enough to recurse can't fit in 64 KiB, so it's too large; within the cap it fails on shape.
    ({"raw": b'{"text": "a", "x": ' + b"[" * 200_000 + b"]" * 200_000 + b"}"}, "response too large"),
    ({"raw": b"[" * 30_000 + b"]" * 30_000}, "unexpected response shape"),
    ({"raw": json.dumps([SECRET_TEXT]).encode()}, "unexpected response shape"),
    ({"raw": b"{}"}, "unexpected response shape"),
    ({"raw": b'{"text": 1}'}, "unexpected response shape"),
    ({"raw": b'{"text": null}'}, "unexpected response shape"),
    ({"raw": b'{"text": ["a"]}'}, "unexpected response shape"),
    ({"raw": json.dumps({"text": "a" * 4001}).encode()}, "transcript too long"),
])  # fmt: skip
def test_hostile_bodies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, server_args: dict[str, Any],
                        message: str) -> None:  # fmt: skip
    assert str(failure(tmp_path, monkeypatch, reply(**server_args))) == message


def test_gzip_is_refused_before_a_byte_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = Body([b'{"text": "x"}'])
    gzip = {"content-type": "application/json", "content-encoding": "gzip"}
    server = Server(lambda _r: httpx.Response(200, headers=gzip, stream=body))
    assert str(failure(tmp_path, monkeypatch, server)) == "unexpected content encoding"
    assert body.pulled == 0


def test_body_over_64_kib_is_refused_and_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = Body([b'{"text": "' + b"a" * 65_000, b"b" * 1_000, b'"}'])
    assert str(failure(tmp_path, monkeypatch, body_reply(body))) == "response too large"
    assert body.closed and body.pulled == 2


def test_exactly_4000_code_points_is_fine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    result = asyncio.run(env.stt(reply({"text": "\xe9" * 4000})).transcribe(stt_request()))
    assert result.text == "\xe9" * 4000


@pytest.mark.parametrize(("raw", "clean"), [
    ("a\x00b\u202ec\r\nd", "a bc d"),
    ("  Open\tSafari \u2028now\u2029 ", "Open Safari now"),
    ("zero\u200bwidth\u2066 iso\u2069late", "zerowidth isolate"),
    ("\x1b[31mred\x1b[0m", "[31mred [0m"),
    ("\x85next\x9cline", "next line"),
    ("lone\ud800surrogate", "lonesurrogate"),
    ("", ""),
    (" \n\t ", ""),
])  # fmt: skip
def test_normalise(raw: str, clean: str) -> None:
    assert stt_parse.normalise(raw) == clean


def test_empty_text_is_a_valid_empty_final(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = SttEnv(tmp_path, monkeypatch)
    assert asyncio.run(env.stt(reply({"text": " \n"})).transcribe(stt_request())).text == ""
