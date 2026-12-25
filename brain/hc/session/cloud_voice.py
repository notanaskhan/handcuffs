"""An app tree's cloud speech wiring (ADR 0088): routing.toml's streaming `[stt]` route, the provider, the
brain's `CloudSpeech` session and the relay's `CloudMerge`, built once when the tree starts.

hc.app and hc.cli may not import providers or wire (plan § 2.1), so this lives in session (which never imports
hc.app: the relay is passed in):
- `attach(relay, route, ...)`: for a route that streams (`[stt] provider = "deepgram"`, `mode = "cloud"`),
  builds the Flux provider and binds the relay to it; for any other route it does nothing and speech stays
  on this Mac. App trees are never in Private mode (`private=False`), so `private_app` is None; the client
  also refuses to stream while its own Private mode is latched.
- `CloudVoice.handle(message)`: the client's `audio_begin` / `audio_frame` / `audio_end` (session agent) into
  `CloudSpeech`; a frame that isn't whole 16-bit samples within 80 ms is dropped.
Nothing here logs or stores audio, keyterms or text.
"""

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any

from hc.audio.cloud import CloudSpeech
from hc.core.clock import Clock
from hc.providers.routing_config import JobRoute
from hc.providers.stt_flux import FluxProvider
from hc.providers.stt_stream import StreamingStt
from hc.wire.audio import frame_pcm
from hc.wire.codec import AudioBegin, AudioEnd, AudioFrame
from hc.wire.common import SESSION_AGENT

__all__ = ["CloudVoice", "attach", "for_tree", "is_audio"]


def is_audio(message: object) -> bool:
    return isinstance(message, AudioBegin | AudioFrame | AudioEnd) and message.agent == SESSION_AGENT


def _later(delay: float, callback: Callable[[], None]) -> Any:
    return asyncio.get_running_loop().call_later(delay, callback)


class CloudVoice:
    def __init__(self, speech: CloudSpeech | None, relay: Any = None) -> None:
        self.speech = speech  # None: speech stays on this Mac; audio messages are dropped
        self._relay = relay

    def handle(self, message: Any) -> None:
        if self.speech is None or not is_audio(message):
            return
        body = message.body
        relay = self._relay  # security pass: only the open utterance the brain asked to stream
        if relay is None or relay.active != body.utterance_id or not relay.streams(body.utterance_id):
            return
        stopped = getattr(relay, "_stopped", None)  # re-check MEDIUM: after a stop no audio goes out
        if callable(stopped) and stopped():
            with contextlib.suppress(Exception):
                self.speech.abort(body.utterance_id)
            return
        if isinstance(message, AudioBegin):
            self.speech.begin(body.utterance_id, body.keyterms)
        elif isinstance(message, AudioFrame):
            pcm = frame_pcm(body)
            if pcm is not None:
                self.speech.frame(body.utterance_id, pcm)
        else:
            self.speech.end(body.utterance_id)

    async def close(self) -> None:
        if self.speech is None:
            return
        with contextlib.suppress(Exception):
            await self.speech.close()


def attach(relay: Any, route: JobRoute | None, *, clock: Clock, eager: Callable[[str], None],
           span: Callable[[str, float, str], None] | None = None,
           provider: StreamingStt | None = None, later: Any = None,
           recheck: Callable[[], bool] | None = None) -> CloudVoice | None:  # fmt: skip
    """`provider` and `later` are test seams; the app passes neither. `recheck()` is asked at each press too
    (security pass: routing.toml read again, so a switch to on_device stops streaming without a restart)."""
    if route is None or not route.streams or route.stream_config is None:
        return None
    adapter = provider if provider is not None else FluxProvider(route.stream_config)
    speech = CloudSpeech(adapter, route, private_app=None, sink=_Sink(relay), clock=clock, span=span)

    def wanted() -> bool:
        return speech.wanted() and (recheck is None or recheck())

    relay.bind_cloud(wanted, eager=eager, later=later or _later, abort=speech.abort)
    return CloudVoice(speech, relay)


def for_tree(relay: Any, loader: Callable[[], Any] | None, *, clock: Clock, eager: Callable[[str], None],
             span: Callable[[str, float, str], None] | None = None) -> CloudVoice:  # fmt: skip
    """The app tree's cloud speech, from routing.toml read once at tree start (the tree's own loader)."""
    from hc.session import voice_support

    def read() -> Any:
        return voice_support.stt_route(loader) if loader is not None else voice_support.stt_route()

    def still_streams() -> bool:
        route = read()
        return route is not None and route.streams

    return attach(relay, read(), clock=clock, eager=eager, span=span, recheck=still_streams) or CloudVoice(
        None
    )


class _Sink:
    def __init__(self, relay: Any) -> None:
        self._relay = relay

    def partial(self, utt: str, text: str) -> None:
        self._relay.cloud_partial(utt, text)

    def eager(self, utt: str, text: str) -> None:
        self._relay.cloud_eager(utt, text)

    def final(self, utt: str, text: str) -> None:
        self._relay.cloud_final(utt, text)

    def failed(self, utt: str) -> None:
        self._relay.cloud_failed(utt)
