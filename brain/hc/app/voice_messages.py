"""Push-to-talk app-channel messages, brain → app (app channel v1.2, F102, ADR 0043).

- `mic{id, state, reason}`: where the utterance is. The client's `listen_status` states pass through
  unchanged; the brain adds its own refusals (`stt_not_on_device`, `routing_unavailable`, `no_client_voice`).
  A reason iff `refused`. `listening`, `finishing` and `max_duration` are not terminal.
- ADR 0083: `mic.echo` is the client's microphone echo mode on `listening` (`cancelled`: voice processing
  takes the Mac's own sound out; `raw`: it doesn't), null otherwise. The app lets speech through while Atlas
  talks (barge-in) only when it is `cancelled`.
- `heard{id, final, text}`: the user's own transcript, partials then one final. The only free text the brain
  sends the app: untrusted, sanitised by the app on display, cleaned again before it can become a task, and
  never logged here.

Encoding refuses anything out of range (ValueError) instead of sending it; it never truncates.
"""

from dataclasses import dataclass
from typing import Final, Literal, get_args

from hc.app.channel import UTT_ID, encode_line

HEARD_MAX: Final = 4000  # the v1 transcript cap
# The client's states and reasons, as hc.wire.session has them (hc.app may not import wire, plan § 2.1);
# tests/unit/app/test_voice_messages.py holds the two equal.
ListenState = Literal[
    "listening", "finishing", "max_duration", "finished", "cancelled", "stopped", "timed_out",
    "speech_failed", "audio_failed", "refused",
]  # fmt: skip
ListenRefusal = Literal[
    "stopped", "private_mode_invalid", "busy", "microphone_denied", "microphone_not_determined",
    "stt_assets_not_installed", "stt_assets_downloading", "stt_locale_unsupported", "stt_device_unsupported",
    "speech_failed", "audio_failed",
]  # fmt: skip
BrainReason = Literal["stt_not_on_device", "routing_unavailable", "no_client_voice"]
MicReason = ListenRefusal | BrainReason
STATES: Final = get_args(ListenState)
REASONS: Final = get_args(ListenRefusal) + get_args(BrainReason)
TERMINAL: Final = frozenset(STATES) - {"listening", "finishing", "max_duration"}


EchoMode = Literal["cancelled", "raw"]
ECHOES: Final = get_args(EchoMode)
SpeechWhere = Literal["on_device", "cloud"]  # ADR 0088 (app channel 1.16)
SPEECH: Final = get_args(SpeechWhere)


@dataclass(frozen=True, slots=True)
class Mic:
    id: str
    state: ListenState
    reason: MicReason | None
    echo: EchoMode | None = None
    speech: SpeechWhere | None = None  # ADR 0088: only on listening; omitted from the line when None


@dataclass(frozen=True, slots=True)
class Heard:
    id: str
    final: bool
    text: str


def _id(utt: object) -> None:
    if not isinstance(utt, str) or UTT_ID.fullmatch(utt) is None:
        raise ValueError("invalid utterance id")


def encode_mic(m: Mic) -> bytes:
    _id(m.id)
    if m.state not in STATES:
        raise ValueError("invalid state")
    if (m.state == "refused") != (m.reason is not None) or (m.reason is not None and m.reason not in REASONS):
        raise ValueError("invalid reason")
    if m.echo is not None and (m.echo not in ECHOES or m.state != "listening"):
        raise ValueError("invalid echo")
    body: dict[str, object] = {"echo": m.echo, "id": m.id, "reason": m.reason, "state": m.state}
    if m.speech is not None:
        if m.speech not in SPEECH or m.state != "listening":
            raise ValueError("invalid speech")
        body["speech"] = m.speech
    return encode_line("mic", body)


def encode_heard(h: Heard) -> bytes:
    _id(h.id)
    if type(h.final) is not bool or not isinstance(h.text, str) or len(h.text) > HEARD_MAX:
        raise ValueError("invalid heard")
    return encode_line("heard", {"id": h.id, "final": h.final, "text": h.text})
