"""The one way the brain turns an utterance's audio into a transcript (F095, docs/sprints/F095.md rev 2).

`transcribe_utterance` takes the Router's sealed `SpeechRoute` (route and adapter issued together) and
checks, before the adapter is touched, in this order:
1. on-device speech -> `SttRefused("on_device")`: the client transcribes it; the brain has no audio path;
2. anything that isn't a Router-issued `SpeechRoute` -> TypeError;
3. the route and the adapter disagree about whether audio leaves this Mac -> `SttRefused("mismatch")`, in
   any mode (the adapter's view comes from its own config);
4. Private mode (`private_app` set: `hc run --private`, `Session.private_app`, fixed for the session) and
   either view leaves this Mac (a cloud or any custom host) -> `SttRefused("private_mode")`. A whisper.cpp
   server on its usual local host stays allowed: nothing leaves;
5. no audio -> an empty final, with no request.
Only then is the request made. `private_app` is keyword-only with no default, so no caller can forget it.

Spans (`stt_request`): one per request (ok / timeout / error / cancelled), and one `refused` span with 0 ms
for a mismatch or Private-mode refusal. On-device writes none: no request was possible. Spans carry the
agent, provider, model and outcome only; never text or audio. A timing problem never reaches the caller.

ADR 0088 streaming: `check_stream(route, provider, private_app=)` is the same rule for a streaming route
(Deepgram Flux), checked before any socket opens: not a streaming route -> `on_device`; the route and the
adapter disagree -> `mismatch`; Private mode -> `private_mode` (a streaming route always leaves this Mac).

The transcript is untrusted data (spec S-10): it becomes a task only through the existing path that fences
it and gates every action. Nothing here acts.
"""

import asyncio
import contextlib

from hc.core.clock import Clock
from hc.core.ids import AgentId
from hc.core.refs import require
from hc.core.spans import SpanRecorder
from hc.providers.base import ProviderTimeout
from hc.providers.routing import OnDeviceSTT, SpeechRoute
from hc.providers.routing_config import JobRoute
from hc.providers.stt import SpeechAudio, SttRequest
from hc.providers.stt_stream import StreamingStt
from hc.wire.session import TranscriptBody

__all__ = ["MISMATCH", "ON_DEVICE", "PRIVATE", "SttRefused", "check_stream", "transcribe_utterance"]

ON_DEVICE = "hc: speech is transcribed on this Mac by the client; the brain has no audio for it."
MISMATCH = "hc: speech refused: the [stt] route and its adapter disagree about where the audio would go."
PRIVATE = (
    "hc: speech stays on this Mac in Private mode; the [stt] route ({provider}) would send it to {host}."
)
REASONS = frozenset({"on_device", "mismatch", "private_mode"})


class SttRefused(Exception):
    """Speech was refused before any request. Not a ProviderError, so it can't be discarded as one."""

    def __init__(self, reason: str, message: str) -> None:
        if reason not in REASONS:
            raise ValueError("unknown refusal reason")
        super().__init__(message)
        self.reason = reason


async def transcribe_utterance(stt: SpeechRoute | OnDeviceSTT, audio: SpeechAudio, *, utterance_id: str,
                               private_app: str | None, agent: AgentId, timing: SpanRecorder,
                               clock: Clock) -> TranscriptBody:  # fmt: skip
    if isinstance(stt, OnDeviceSTT):
        raise SttRefused("on_device", ON_DEVICE)
    if type(stt) is not SpeechRoute:
        raise TypeError("transcribe_utterance needs the Router's SpeechRoute")
    require(audio, SpeechAudio, "audio")
    require(agent, AgentId, "agent")
    if private_app is not None:
        require(private_app, str, "private_app")
    # Built first: it validates the utterance id before anything else happens.
    empty = TranscriptBody(utterance_id=utterance_id, is_final=True, text="", confidence_pct=None,
                           audio_end_us=0)  # fmt: skip
    route, provider = stt.route, stt.provider
    model = str(route.model)
    request = SttRequest(agent, model, audio)
    start = clock.monotonic_ns()

    def span(outcome: str) -> None:
        ms = max(0, clock.monotonic_ns() - start) / 1e6
        with contextlib.suppress(Exception):
            timing.span(agent=agent, span="stt_request", ms=ms, model=model, provider=provider.name,
                        outcome=outcome)  # fmt: skip

    if route.leaves_mac != provider.leaves_mac:
        span("refused")
        raise SttRefused("mismatch", MISMATCH)
    if private_app is not None and (route.leaves_mac or provider.leaves_mac):
        span("refused")
        raise SttRefused("private_mode", PRIVATE.format(provider=route.provider_name, host=route.host))
    if not audio.pcm16:
        return empty
    outcome = "error"
    try:
        result = await provider.transcribe(request)
        outcome = "ok"
    except ProviderTimeout:
        outcome = "timeout"
        raise
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    finally:
        span(outcome)
    return TranscriptBody(utterance_id=utterance_id, is_final=True, text=result.text, confidence_pct=None,
                          audio_end_us=result.audio_ms * 1000)  # fmt: skip


def check_stream(route: JobRoute, provider: StreamingStt, *, private_app: str | None) -> None:
    """ADR 0088: raise `SttRefused` unless audio may stream to this provider now."""
    if not isinstance(route, JobRoute) or not route.streams:
        raise SttRefused("on_device", ON_DEVICE)
    if route.leaves_mac != provider.leaves_mac:
        raise SttRefused("mismatch", MISMATCH)
    if private_app is not None:
        raise SttRefused("private_mode", PRIVATE.format(provider=route.provider_name, host=route.host))
