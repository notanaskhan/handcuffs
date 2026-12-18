"""F034 security review LOW (c): a `stop` line from the authenticated peer that fails schema validation still
stops (as `button`), and still counts as a bad line. Nothing else that fails validation is ever handled."""

import asyncio
import json
import secrets
from pathlib import Path

from hc.server.server import SessionEvent
from hc.wire.codec import Stop
from unit.server.stall import until_or_snapshot
from unit.server.support import closed, line, running, until


def bad_stop(**overrides: object) -> bytes:
    msg = {"agent": "agt_session", "body": {"source": "bogus"}, "id": "msg_" + secrets.token_hex(8),
           "ts_ns": 2, "type": "stop", "v": 1, **overrides}  # fmt: skip
    return (json.dumps(msg) + "\n").encode()


def test_an_invalid_stop_line_still_stops_as_a_button_stop(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            _, writer, _ = await h.authed()
            writer.write(bad_stop() + bad_stop(body={}, extra=1))
            await writer.drain()
            await until(lambda: len(h.got) == 2)
            assert all(isinstance(m, Stop) and m.body.source == "button" for m in h.got)
            assert all(m.agent == "agt_session" for m in h.got)

    asyncio.run(main())


def test_only_an_exact_stop_type_counts_and_each_is_still_a_bad_line(short_tmp: Path) -> None:
    async def main() -> None:
        async with running(short_tmp / "run") as h:
            reader, writer, _ = await h.authed()
            others = [bad_stop(type="Stop"), bad_stop(type="stopped"), b'["stop"]\n', b'"stop"\n', line()]
            writer.write(b"".join(others))
            await writer.drain()
            await asyncio.sleep(0.05)
            assert h.got == []
            writer.write(bad_stop() * 11)  # 5 + 11 = 16 bad lines in a row: the session ends
            await writer.drain()
            await closed(reader)
            await until(lambda: len(h.events) == 2)
            assert h.events[1] == SessionEvent("disconnected", "bad_lines")
            assert len(h.got) == 11 and all(isinstance(m, Stop) for m in h.got)

    asyncio.run(main())


def nested_stop(depth: int) -> bytes:
    head = '{"agent":"agt_session","body":{"source":"button"},"id":"msg_0001nested","ts_ns":2,"type":"stop",'
    return (head + '"v":1,"x":' + "[" * depth + "]" * depth + "}\n").encode()


def test_a_deeply_nested_stop_line_stops_as_button_and_keeps_the_connection(short_tmp: Path) -> None:
    """Security re-check LOW 2: nesting that fails validation but still decodes stops as `button`; nesting
    too deep to decode at all (RecursionError) is one bad line, never a torn-down connection."""

    async def main() -> None:
        async with running(short_tmp / "run") as h:
            reader, writer, _ = await h.authed()
            writer.write(nested_stop(400))
            await writer.drain()
            await until(lambda: len(h.got) == 1)
            assert isinstance(h.got[0], Stop) and h.got[0].body.source == "button"
            writer.write(nested_stop(200_000))  # usually too deep to decode (3.14's limit is stack-based)
            writer.write(bad_stop())  # the connection is still up and still reading
            await writer.drain()
            # Either way a bad line; if it decodes it also stops as `button`: 2 or 3 stops, never fewer.
            await until_or_snapshot(h, writer, lambda: len(h.got) >= 2, timeout=20.0)
            assert all(isinstance(s, Stop) and s.body.source == "button" for s in h.got)
            assert h.events == [SessionEvent("authenticated")]
            writer.write(b"x\n" * 13)  # 400-deep, 200000-deep, bad_stop + 13 = 16 bad lines in a row
            await writer.drain()
            await closed(reader, timeout=20.0)
            await until(lambda: len(h.events) == 2, timeout=20.0)
            assert h.events[1] == SessionEvent("disconnected", "bad_lines")

    asyncio.run(main())
