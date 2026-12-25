"""Client -> brain audio for cloud speech (ADR 0088, protocol v1.23).

Sent only for an utterance whose `listen{start}` carried `stream: true`, after the client's on-device voice
detection heard speech: `audio_begin` (with up to 50 keyterms: app names and, with Contacts granted, first
names), then `audio_frame`s of at most 80 ms of 16 kHz mono PCM16 (2560 bytes, base64), then `audio_end` with
how many frames the client dropped to keep its queue bounded. The audio and keyterms are the user's own data:
the reprs show sizes only and nothing here is logged.
"""

import base64
import binascii
from typing import Annotated

from pydantic import Field, StringConstraints

from hc.wire.common import UtteranceId, Wire

__all__ = ["MAX_FRAME_BYTES", "AudioBeginBody", "AudioEndBody", "AudioFrameBody", "frame_pcm"]

MAX_FRAME_BYTES = 2560  # 80 ms at 16 kHz, 16-bit mono
Keyterm = Annotated[str, StringConstraints(pattern=r"^[^\x00-\x1f\x7f]{1,40}$")]
BASE64 = r"^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$"
Pcm = Annotated[str, StringConstraints(min_length=4, max_length=3416, pattern=BASE64)]
Seq = Annotated[int, Field(ge=0, le=100_000)]


class AudioBeginBody(Wire):
    utterance_id: UtteranceId
    keyterms: Annotated[list[Keyterm], Field(max_length=50, repr=False)]


class AudioFrameBody(Wire):
    utterance_id: UtteranceId
    seq: Seq
    pcm: Annotated[Pcm, Field(repr=False)]


class AudioEndBody(Wire):
    utterance_id: UtteranceId
    dropped: Seq


def frame_pcm(body: AudioFrameBody) -> bytes | None:
    """The frame's PCM bytes, or None when they aren't whole 16-bit samples within the 80 ms bound."""
    try:
        pcm = base64.b64decode(body.pcm, validate=True)
    except binascii.Error, ValueError:
        return None
    if not pcm or len(pcm) % 2 or len(pcm) > MAX_FRAME_BYTES:
        return None
    return pcm
