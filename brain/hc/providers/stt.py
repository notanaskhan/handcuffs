"""Speech-to-text types shared by the brain's STT adapters (F095, docs/sprints/F095.md rev 2, ADR 0019).

Audio is one finished utterance of mono signed 16-bit little-endian PCM at 16 kHz (whisper's native rate),
at most MAX_AUDIO_S long. It lives only in memory: no type here has a repr, str or error that holds a byte
of it, and nothing writes it anywhere (guardrail `no_audio_io`).

`stt_usual_host` is the one place that says which host is a provider's usual one, for the routing parser
(custom-host labelling) and for the adapter's own leaves-the-Mac view (rev 2 item 2): openai's usual host is
https `api.openai.com` with no port; whisper_cpp's is any local host. The "any local host" rule is for
`[stt]` only (`STT_LOCAL_PROVIDERS`); the model jobs' `LOCAL_PROVIDERS` is a separate set.
"""

from dataclasses import dataclass, field
from typing import Protocol

import httpx

from hc.core.ids import AgentId
from hc.core.refs import require
from hc.telemetry.timing import check_model

__all__ = ["MAX_AUDIO_S", "MAX_PCM_BYTES", "SAMPLE_RATE", "STT_DEFAULT_PATHS", "STT_DEFAULT_URLS",
           "STT_LOCAL_PROVIDERS", "STT_PATHS", "STT_PROVIDERS", "SpeechAudio", "SttProvider", "SttRequest",
           "SttResult", "stt_usual_host"]  # fmt: skip

SAMPLE_RATE = 16_000
BYTES_PER_MS = SAMPLE_RATE * 2 // 1000  # 32: one channel of 16-bit samples
MAX_AUDIO_S = 60
MAX_PCM_BYTES = SAMPLE_RATE * 2 * MAX_AUDIO_S  # 1_920_000
STT_PROVIDERS = ("openai", "whisper_cpp")
STT_LOCAL_PROVIDERS = frozenset({"whisper_cpp"})
STT_DEFAULT_URLS = {"openai": "https://api.openai.com/v1", "whisper_cpp": "http://127.0.0.1:8080"}
STT_DEFAULT_PATHS = {"openai": "audio/transcriptions", "whisper_cpp": "inference"}
STT_PATHS = frozenset(STT_DEFAULT_PATHS.values())


@dataclass(frozen=True, slots=True)
class SpeechAudio:
    pcm16: bytes = field(repr=False)
    sample_rate: int = SAMPLE_RATE

    def __post_init__(self) -> None:
        if type(self.pcm16) is not bytes:
            raise TypeError("pcm16 must be bytes")
        if type(self.sample_rate) is not int or self.sample_rate != SAMPLE_RATE:
            raise ValueError("audio must be 16 kHz")
        if len(self.pcm16) % 2:
            raise ValueError("audio must be whole 16-bit samples")
        if len(self.pcm16) > MAX_PCM_BYTES:
            raise ValueError(f"audio is longer than {MAX_AUDIO_S} s")

    @property
    def duration_ms(self) -> int:
        return len(self.pcm16) // BYTES_PER_MS

    def __repr__(self) -> str:
        return f"SpeechAudio({len(self.pcm16)} bytes, {self.duration_ms} ms)"


@dataclass(frozen=True, slots=True)
class SttRequest:
    agent: AgentId
    model: str
    audio: SpeechAudio

    def __post_init__(self) -> None:
        require(self.agent, AgentId, "agent")
        check_model(self.model)
        require(self.audio, SpeechAudio, "audio")

    def __repr__(self) -> str:
        return f"SttRequest(agent={self.agent!r}, model={self.model!r}, audio={self.audio!r})"


@dataclass(frozen=True, slots=True)
class SttResult:
    text: str
    audio_ms: int

    def __repr__(self) -> str:
        return f"SttResult({len(self.text)} chars, {self.audio_ms} ms)"  # never the transcript


class SttProvider(Protocol):
    name: str
    leaves_mac: bool  # the adapter's own view, from its own config

    async def transcribe(self, request: SttRequest) -> SttResult: ...


def stt_usual_host(provider: str, url: httpx.URL, local: bool) -> bool:
    if provider in STT_LOCAL_PROVIDERS:
        return local
    usual = httpx.URL(STT_DEFAULT_URLS[provider])
    return url.scheme == "https" and url.host == usual.host and url.port is None
