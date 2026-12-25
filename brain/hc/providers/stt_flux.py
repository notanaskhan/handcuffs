"""Deepgram Flux streaming speech-to-text (ADR 0088), behind `hc.providers.stt_stream`.

One WebSocket per listening stretch: `wss://api.deepgram.com/v2/listen` with `model`,
`encoding=linear16`, `sample_rate=16000`, **`mip_opt_out=true` always** (Deepgram keeps no audio or
transcript from the request: it leaves the Model Improvement Program), optional `eot_threshold`,
`eager_eot_threshold`, `eot_timeout_ms` and up to `MAX_KEYTERMS` `keyterm` values (app names and, with
Contacts granted, first names). Audio goes as binary frames; `ForceEndTurn` ends a turn when the client's pause ended the utterance; `CloseStream` ends the stream.
Flux rejects the `KeepAlive` message, so liveness is the library's WebSocket pings.

Docs checked 2026-12-25: https://developers.deepgram.com/docs/flux/quickstart,
https://developers.deepgram.com/reference/speech-to-text/listen-flux (models incl. `flux-general-en-v1.5`,
`keyterm`, `mip_opt_out`, TurnInfo events, `ForceEndTurn`, `CloseStream`, `FatalError`),
https://developers.deepgram.com/docs/keyterm, https://developers.deepgram.com/docs/the-deepgram-model-improvement-partnership-program,
https://developers.deepgram.com/docs/audio-keep-alive. websockets 17.4 (pinned; PyPI 2026-10-30):
https://websockets.readthedocs.io/en/stable/reference/asyncio/client.html.

Security, as the HTTP adapters (spec S-11, S-14): the key is read from the env (the app puts the Keychain key
there) at each open and lives only in the handshake's `Authorization: Token` header; no proxy from the
environment; redirects are never followed (the key would go with them); no compression; at most 64 KiB per
message; every failure is a `StreamFailed` with a fixed message, raised outside any handler. Audio and
transcript never reach a log, an error, a repr or a file.
"""

import asyncio
import contextlib
import json
import math
import re
import urllib.parse
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from hc.providers import http_common as http
from hc.providers.stt import SAMPLE_RATE
from hc.providers.stt_stream import StreamEvent, StreamFailed

__all__ = ["DEFAULT_MODEL", "FLUX_URL", "MAX_KEYTERMS", "FluxConfig", "FluxProvider", "clean_keyterms",
           "flux_url", "parse_event"]  # fmt: skip

FLUX_URL = "https://api.deepgram.com/v2/listen"  # https form for routing's host checks; dialled as wss
DEFAULT_MODEL = "flux-general-en-v1.5"
MODELS = frozenset({"flux-general-en", "flux-general-en-v1.0", "flux-general-en-v1.5", "flux-general-multi",
                    "flux-general-multi-v1.0", "flux-general-multi-v1.5"})  # fmt: skip
MAX_KEYTERMS = 50
MAX_KEYTERM_CHARS = 40
MAX_MESSAGE = 64 * 1024
OPEN_FAILED = "speech stream: could not connect"
BROKEN = "speech stream: connection lost"
NO_KEY = "speech stream: no key"
PROVIDER_FAILED = "speech stream: the provider reported an error"
_EVENTS = {"Update": "partial", "StartOfTurn": "partial", "EagerEndOfTurn": "eager", "TurnResumed": "resumed",
           "EndOfTurn": "final"}  # fmt: skip
_KEYTERM = re.compile(r"[^\W_][\w .'&+\-]*", re.UNICODE)


@dataclass(frozen=True, slots=True)
class FluxConfig:
    key_env: str = "HC_DEEPGRAM_KEY"
    model: str = DEFAULT_MODEL
    eot_threshold: float | None = None  # 0.5-0.9 (Deepgram default 0.7)
    eager_eot_threshold: float | None = None  # 0.3-0.9; off unless set
    eot_timeout_ms: int | None = None  # 500-10000 (Deepgram default 5000)
    connect_s: float = 5.0
    base_url: str = FLUX_URL  # fixed; routing never takes a base_url for deepgram

    def __post_init__(self) -> None:
        http.check_key_env(self.key_env)
        if self.model not in MODELS:
            raise ValueError("model: not a Flux model")
        _range("eot_threshold", self.eot_threshold, 0.5, 0.9)
        _range("eager_eot_threshold", self.eager_eot_threshold, 0.3, 0.9)
        if self.eot_timeout_ms is not None and (type(self.eot_timeout_ms) is not int
                                                or not 500 <= self.eot_timeout_ms <= 10_000):  # fmt: skip
            raise ValueError("eot_timeout_ms: 500 to 10000")
        if self.eager_eot_threshold is not None and self.eager_eot_threshold > (self.eot_threshold or 0.7):
            raise ValueError("eager_eot_threshold: must not be above eot_threshold")
        _range("connect_s", self.connect_s, 0.5, 30.0)
        if self.base_url != FLUX_URL:
            raise ValueError("base_url: fixed")

    def __repr__(self) -> str:
        return f"FluxConfig(model={self.model!r})"  # no key env name, no URL


def _range(name: str, value: object, low: float, high: float) -> None:
    if value is None:
        return
    if not isinstance(value, int | float) or type(value) is bool or not math.isfinite(value):
        raise ValueError(f"{name}: {low} to {high}")
    if not low <= value <= high:
        raise ValueError(f"{name}: {low} to {high}")


def clean_keyterms(terms: Sequence[str]) -> list[str]:
    """Distinct (case-insensitive), one-line, letter-led terms of at most 40 characters; the first 50."""
    out: list[str] = []
    seen: set[str] = set()
    for term in terms:
        if type(term) is not str or not term.strip(" ").isprintable():
            continue
        text = " ".join(term.split())
        if not text or len(text) > MAX_KEYTERM_CHARS or not _KEYTERM.fullmatch(text):
            continue
        if text.casefold() in seen:
            continue
        seen.add(text.casefold())
        out.append(text)
        if len(out) == MAX_KEYTERMS:
            break
    return out


def flux_url(config: FluxConfig, keyterms: Sequence[str]) -> str:
    """The wss URL. `mip_opt_out=true` is always present (zero retention); it can't be turned off."""
    params: list[tuple[str, str]] = [("model", config.model), ("encoding", "linear16"),
                                     ("sample_rate", str(SAMPLE_RATE)), ("mip_opt_out", "true")]  # fmt: skip
    if config.eot_threshold is not None:
        params.append(("eot_threshold", f"{config.eot_threshold:g}"))
    if config.eager_eot_threshold is not None:
        params.append(("eager_eot_threshold", f"{config.eager_eot_threshold:g}"))
    if config.eot_timeout_ms is not None:
        params.append(("eot_timeout_ms", str(config.eot_timeout_ms)))
    params += [("keyterm", term) for term in clean_keyterms(keyterms)]
    return (
        "wss" + FLUX_URL[len("https") :] + "?" + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    )


def parse_event(message: object) -> StreamEvent | None:
    """One server message -> an event, or None for the ones we don't use (Connected, Warning, ...).
    Anything malformed or an error message is an `error` event: the stream is not trusted any further."""
    if type(message) is not str or len(message) > MAX_MESSAGE:
        return StreamEvent("error")
    data: Any = None
    try:
        data = json.loads(message)
    except ValueError:
        data = None
    if not isinstance(data, dict) or type(data.get("type")) is not str:
        return StreamEvent("error")
    kind = data["type"]
    if kind in ("Error", "FatalError", "ConfigureFailure"):
        return StreamEvent("error")
    if kind != "TurnInfo":
        return None
    event, text, turn = data.get("event"), data.get("transcript", ""), data.get("turn_index", 0)
    if event not in _EVENTS or type(text) is not str or type(turn) is not int or turn < 0:
        return StreamEvent("error")
    if event == "StartOfTurn" and not text:
        return None
    return StreamEvent(_EVENTS[event], " ".join(text.split()), turn)  # type: ignore[arg-type]


class Socket(Protocol):
    """The part of a websockets client connection the stream uses (tests pass a scripted fake)."""

    async def send(self, message: str | bytes) -> None: ...

    async def recv(self) -> str | bytes: ...

    async def close(self) -> None: ...


Connect = Callable[[str, dict[str, str], float], Awaitable[Socket]]


async def _ws_connect(url: str, headers: dict[str, str], open_s: float) -> Socket:
    from websockets.asyncio.client import connect

    class _NoRedirect(connect):
        def process_redirect(self, exc: Exception) -> Exception | str:
            return exc  # never follow: the key is in the handshake headers

    socket = await _NoRedirect(url, additional_headers=headers, user_agent_header="handcuffs", proxy=None,
                               compression=None, open_timeout=open_s, ping_interval=5, ping_timeout=10,
                               close_timeout=2, max_size=MAX_MESSAGE, max_queue=64)  # fmt: skip
    return socket


class FluxStream:
    def __init__(self, socket: Socket) -> None:
        self._socket = socket
        self._closed = False

    async def send(self, pcm16: bytes) -> None:
        if self._closed or not pcm16:
            return
        await self._guard(self._socket.send(bytes(pcm16)))

    async def end_turn(self) -> None:
        if not self._closed:
            await self._guard(self._socket.send('{"type":"ForceEndTurn"}'))

    async def events(self) -> AsyncIterator[StreamEvent]:
        while not self._closed:
            message: str | bytes | None = None
            try:
                message = await self._socket.recv()
            except asyncio.CancelledError:
                raise
            except Exception:  # closed or broken: one error event, then nothing
                message = None
            if message is None:
                if not self._closed:
                    yield StreamEvent("error")
                return
            event = parse_event(message)
            if event is not None:
                yield event
                if event.kind == "error":
                    return

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(Exception):  # already gone
            await self._socket.send('{"type":"CloseStream"}')
        with contextlib.suppress(Exception):  # already gone
            await self._socket.close()

    async def _guard(self, work: Awaitable[None]) -> None:
        failed = False
        try:
            await work
        except asyncio.CancelledError:
            raise
        except Exception:
            failed = True
        if failed:
            raise StreamFailed(BROKEN)


class FluxProvider:
    name = "deepgram"
    leaves_mac = True

    def __init__(self, config: FluxConfig, *, connect: Connect | None = None) -> None:
        if not isinstance(config, FluxConfig):
            raise TypeError("FluxProvider needs a FluxConfig")
        self._config = config
        self._connect = connect or _ws_connect

    async def open(self, *, keyterms: Sequence[str]) -> FluxStream:
        key, problem = http.read_key(self._config.key_env, required=True)
        if key is None or problem is not None:
            raise StreamFailed(NO_KEY)
        url = flux_url(self._config, keyterms)
        socket: Socket | None = None
        try:
            opening = self._connect(url, {"Authorization": "Token " + key}, self._config.connect_s)
            socket = await asyncio.wait_for(opening, self._config.connect_s + 1)
        except asyncio.CancelledError:
            raise
        except Exception:  # the library's message may hold the URL: never used
            socket = None
        if socket is None:
            raise StreamFailed(OPEN_FAILED)
        return FluxStream(socket)
