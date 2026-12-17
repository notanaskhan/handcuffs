"""Shared fakes for the F095 STT tests: fake PCM with a marker, a fixed boundary, MockTransport replies.
No sockets, no files, no real keys (the compat helpers' FAKE_KEY in a monkeypatched env)."""

import json
import struct
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from hc.core.ids import AgentId
from hc.providers.stt import SpeechAudio, SttRequest
from hc.providers.stt_openai import OpenAISttProvider, SttConfig
from unit.providers.compat_helpers import ENV, Body, Env, Server

PCM_MARK = b"\x11\x22PCMMARK\x33\x44"  # 12 bytes: whole samples, easy to scan for
HEX = "0123456789abcdef0123456789abcdef"
BOUNDARY = "hc-" + HEX
OPENAI = "https://api.openai.com/v1"
WHISPER = "http://127.0.0.1:8080"
JSON = "application/json"
AGENT = AgentId("agt_session")


def pcm(ms: int) -> bytes:
    size = ms * 32
    return (PCM_MARK * (size // len(PCM_MARK) + 1))[:size]


def audio(ms: int = 1000) -> SpeechAudio:
    return SpeechAudio(pcm(ms))


def stt_request(ms: int = 1000, model: str = "whisper-1") -> SttRequest:
    return SttRequest(AGENT, model, audio(ms))


def fixed(*hexes: str) -> Callable[[], str]:
    values: Iterator[str] = iter(hexes or (HEX,) * 4)
    return lambda: next(values)


def wav_header(size: int) -> bytes:
    return (b"RIFF" + struct.pack("<I", 36 + size) + b"WAVEfmt " + struct.pack("<I", 16)
            + b"\x01\x00\x01\x00" + struct.pack("<I", 16000) + struct.pack("<I", 32000) + b"\x02\x00\x10\x00"
            + b"data" + struct.pack("<I", size))  # fmt: skip


def expected_body(model: str, data: bytes, language: str | None = None) -> bytes:
    """The golden multipart body, spelled out (RFC 7578)."""
    dash = b"--" + BOUNDARY.encode()
    out = dash + b'\r\nContent-Disposition: form-data; name="model"\r\n\r\n' + model.encode() + b"\r\n"
    out += dash + b'\r\nContent-Disposition: form-data; name="response_format"\r\n\r\njson\r\n'
    if language is not None:
        out += (
            dash
            + b'\r\nContent-Disposition: form-data; name="language"\r\n\r\n'
            + language.encode()
            + b"\r\n"
        )
    out += (dash + b'\r\nContent-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
            b"Content-Type: audio/wav\r\n\r\n" + wav_header(len(data)) + data + b"\r\n")  # fmt: skip
    return out + dash + b"--\r\n"


def reply(obj: Any = None, status: int = 200, ctype: str = JSON, raw: bytes | None = None,
          headers: dict[str, str] | None = None) -> Server:  # fmt: skip
    content = raw if raw is not None else json.dumps(obj).encode()
    return Server(lambda _r: httpx.Response(status, headers={"content-type": ctype, **(headers or {})},
                                            content=content))  # fmt: skip


def body_reply(body: Body, status: int = 200, ctype: str = JSON) -> Server:
    return Server(lambda _r: httpx.Response(status, headers={"content-type": ctype}, stream=body))


class SttEnv(Env):
    def stt(self, server: Server, *, client: httpx.AsyncClient | None = None,
            token: Callable[[], str] | None = None, **cfg: Any) -> OpenAISttProvider:  # fmt: skip
        config = SttConfig(**{"base_url": OPENAI, "key_env": ENV, "name": "openai", **cfg})
        return OpenAISttProvider(config, clock=self.clock, client=client or server.client(),
                                 token=token or fixed())  # fmt: skip
