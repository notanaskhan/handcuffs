"""The STT request body, built in memory (F095 section 2): a WAV of the utterance and a multipart/form-data
body around it (RFC 7578, https://www.rfc-editor.org/rfc/rfc7578).

We encode it ourselves, so the request is byte-for-byte golden and no library path can read a file (httpx's
`files=` accepts file objects; it is never used). Field names and values are a closed ASCII alphabet with no
quote, CR or LF. The boundary is `hc-` + 32 random hex; when it occurs anywhere in the body's parts a second
one is drawn, and a second hit gives up (`build` returns None).
"""

import re
import struct
from collections.abc import Callable

from hc.providers.stt import SAMPLE_RATE, SpeechAudio

__all__ = ["FILENAME", "FILE_TYPE", "build", "encode", "wav_bytes"]

FILENAME = "audio.wav"  # fixed: whisper.cpp prints the filename it receives
FILE_TYPE = "audio/wav"
_NAME = re.compile(r"[a-z_]{1,32}")
_VALUE = re.compile(r"[A-Za-z0-9._:/-]{1,100}")
_BOUNDARY = re.compile(r"hc-[0-9a-f]{32}")


def wav_bytes(audio: SpeechAudio) -> bytes:
    """A 44-byte RIFF/WAVE header (PCM, 1 channel, 16 kHz, 16 bits) followed by the samples."""
    size = len(audio.pcm16)
    fmt = struct.pack("<IHHIIHH", 16, 1, 1, SAMPLE_RATE, SAMPLE_RATE * 2, 2, 16)
    return b"RIFF" + struct.pack("<I", 36 + size) + b"WAVE" + b"fmt " + fmt + b"data" + struct.pack(
        "<I", size) + audio.pcm16  # fmt: skip


def encode(fields: tuple[tuple[str, str], ...], wav: bytes, boundary: str) -> bytes:
    if not _BOUNDARY.fullmatch(boundary):
        raise ValueError("bad multipart boundary")
    dash = b"--" + boundary.encode("ascii")
    parts = []
    for name, value in fields:
        if not _NAME.fullmatch(name) or not _VALUE.fullmatch(value):
            raise ValueError("bad multipart field")
        parts.append(dash + b'\r\nContent-Disposition: form-data; name="' + name.encode("ascii")
                     + b'"\r\n\r\n' + value.encode("ascii") + b"\r\n")  # fmt: skip
    head = f'\r\nContent-Disposition: form-data; name="file"; filename="{FILENAME}"'
    head += f"\r\nContent-Type: {FILE_TYPE}"
    parts.append(dash + head.encode("ascii") + b"\r\n\r\n" + wav + b"\r\n")
    parts.append(dash + b"--\r\n")
    return b"".join(parts)


def build(fields: tuple[tuple[str, str], ...], wav: bytes,
          token: Callable[[], str]) -> tuple[str, bytes] | None:  # fmt: skip
    """(content type, body), or None when two drawn boundaries both occur in the content."""
    for _ in range(2):
        boundary = "hc-" + token()
        mark = boundary.encode("ascii")
        if mark in wav or any(mark in value.encode("ascii") for _, value in fields):
            continue
        return f"multipart/form-data; boundary={boundary}", encode(fields, wav, boundary)
    return None
