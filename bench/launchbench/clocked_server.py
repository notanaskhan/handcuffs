"""F139: the in-process Unix-socket test server (tests/unit/providers/uds_server.py) with a latency profile.

- Fake clock: on the first request of each new connection it advances the shared FakeClock by connect_ms,
  then by first_byte_ms on every streamed (non-HEAD) request. A turn's fake TTFT is therefore exactly
  first_byte_ms + connect_ms x (new connections the turn opened): what the real pool did, priced by the
  profile.
- Wall clock (`sleep_connect`): it also really sleeps connect_ms on a new connection; first_byte_ms isn't
  slept.
- `close_after_reply` (tests only) answers with `Connection: close`, so keep-alive breaks.
No network: the socket lives under the run's temp dir, the only place the offline guard lets anything connect.
"""

import dataclasses
from pathlib import Path

from hc.core.clock import FakeClock
from launchbench.profile import Profile
from unit.providers.pool_helpers import sse_reply
from unit.providers.uds_server import Reply, Seen, UDSServer


class ClockedServer(UDSServer):
    def __init__(self, path: Path, profile: Profile, clock: FakeClock, *, sleep_connect: bool,
                 close_after_reply: bool = False) -> None:  # fmt: skip
        super().__init__(path, self._respond)
        self.profile, self.clock = profile, clock
        self._sleep_connect, self._close = sleep_connect, close_after_reply
        self._served: set[int] = set()

    def _respond(self, seen: Seen) -> Reply:
        reply = sse_reply(seen)
        if seen.conn not in self._served:
            self._served.add(seen.conn)
            self.clock.advance(self.profile.connect_ms * 1_000_000)
            if self._sleep_connect:
                reply.delay_s = self.profile.connect_ms / 1000
        if seen.method != "HEAD":
            self.clock.advance(self.profile.first_byte_ms * 1_000_000)
        if self._close:
            reply = dataclasses.replace(reply, headers={**reply.headers, "connection": "close"})
        return reply
