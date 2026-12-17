"""F139: the one latency profile and the label every output carries (docs/sprints/F139.md)."""

from dataclasses import dataclass

LABEL = ("Synthetic offline bench on fakes. Not a real-world benchmark: no real model, network or app. "
         "Real-model numbers come from F100/F073.")  # fmt: skip


@dataclass(frozen=True, slots=True)
class Profile:
    name: str
    connect_ms: int  # a new connection: stands in for the TCP + TLS handshake a Unix socket doesn't have
    first_byte_ms: int  # the server's time to the first SSE chunk of a turn


LOCAL_SYNTHETIC = Profile("local_synthetic", connect_ms=30, first_byte_ms=20)
