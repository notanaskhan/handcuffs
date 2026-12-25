"""The wire and route side of push-to-talk for app trees (F102, ADR 0043; docs/sprints/F102.md Rev 3 S3/S4).

hc.app and hc.cli may not import wire or providers (plan § 2.1), so the pieces that need them live here:
- `voice_route(load)`: the [stt] route, read once when the tree starts: `on_device`, `not_on_device` (a cloud
  or whisper.cpp route: the brain has no audio path), or `unavailable` (no routing.toml, or one that doesn't
  parse: fail closed, never on-device). Nothing reads a file at press time, except
  that a cloud speech tree re-reads [stt] at each press (ADR 0088 security) so a switch to on_device stops
  streaming at once.
- `listen_message(utt, op, ts_ns)`: the v1.7 `listen` for the client (session agent).
- `client_voice(status, transcript)`: the Router's handler for `listen_status` / `transcript` from the session
  agent; every other message is not voice (`is_voice` False).
- `pool_issued(route)`: a held route's pool may only hold clients the pool issued (F090's provenance check).
- `warm_pool(route, agent, app, timing)`: planner first, then decisions, as `Session.on_input_started`.
"""

import contextlib
import secrets
from collections.abc import Callable
from typing import Any, Literal

from hc.core.ids import AgentId
from hc.core.spans import SpanRecorder
from hc.providers.pool import WARM_JOBS, check_client
from hc.providers.routing import load_routing
from hc.providers.routing_config import ON_DEVICE, JobRoute, RoutingConfig
from hc.wire.codec import AudioBegin, AudioEnd, AudioFrame, Listen, ListenStatus, Transcript
from hc.wire.common import SESSION_AGENT
from hc.wire.session import ListenBody

VoiceRoute = Literal["on_device", "cloud", "not_on_device", "unavailable"]
WIRE_MAJOR = 1


def voice_route(load: Callable[[], RoutingConfig] = load_routing) -> VoiceRoute:
    try:
        route = load().route("stt")
    except Exception:  # RoutingError, OSError, ValueError...: no usable config, so no voice (fail closed)
        return "unavailable"
    if route is None:
        return "unavailable"
    if route.streams:
        return "cloud"  # ADR 0088: deepgram in cloud mode (the client still transcribes on device too)
    if route.provider_name == ON_DEVICE or route.stream_config is not None:
        return "on_device"  # a streaming route in on_device mode sends nothing
    return "not_on_device"


def stt_route(load: Callable[[], RoutingConfig] = load_routing) -> JobRoute | None:
    """ADR 0088: the [stt] route itself (for the cloud wiring); None when routing.toml can't be read."""
    try:
        return load().route("stt")
    except Exception:  # fail closed: no route, so speech stays on this Mac
        return None


def listen_message(utt: str, op: str, ts_ns: int, *, stream: bool = False) -> Listen:
    """ADR 0088: `stream` asks the client to send this utterance's audio (cloud speech); start only."""
    body = ListenBody(utterance_id=utt, op=op, stream=stream and op == "start")  # type: ignore[arg-type]
    return Listen(v=WIRE_MAJOR, id=f"msg_{secrets.token_hex(12)}", agent=SESSION_AGENT, ts_ns=ts_ns,
                  type="listen", body=body)  # fmt: skip


def is_voice(message: object) -> bool:
    return isinstance(message, ListenStatus | Transcript) and message.agent == SESSION_AGENT


def client_voice(status: Callable[[str, str, str | None, str | None], None],
                 transcript: Callable[[str, bool, str], None],
                 audio: Callable[[Any], None] | None = None) -> Callable[[Any], None]:  # fmt: skip
    """ADR 0088: `audio` takes the client's audio_begin / audio_frame / audio_end (cloud speech)."""

    def handle(message: Any) -> None:
        if isinstance(message, AudioBegin | AudioFrame | AudioEnd):
            if audio is not None and message.agent == SESSION_AGENT:
                audio(message)
            return
        if not is_voice(message):
            return
        body = message.body
        if isinstance(message, ListenStatus):
            status(body.utterance_id, body.state, body.reason, body.echo)  # ADR 0083: the mic's echo mode
        else:
            transcript(body.utterance_id, body.is_final, body.text)

    return handle


def pool_issued(route: Any) -> bool:
    pool = getattr(route, "pool", None)
    if pool is None:
        return True
    try:
        for client in pool.clients():
            check_client(client)
    except TypeError, ValueError:
        return False
    return True


def warm_pool(route: Any, *, agent: AgentId, app: str, timing: SpanRecorder | None) -> None:
    pool = getattr(route, "pool", None)
    if pool is None:
        return
    for job in sorted(WARM_JOBS, reverse=True):  # planner first, then decisions
        with contextlib.suppress(ValueError):  # a closed pool: nothing to warm
            pool.warm(job, agent=agent, app=app, timing=timing)
