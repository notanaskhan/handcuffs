"""F037 rev 2 items 1 and 7: the CLI wires safety's TicketKeys into the server; keys live per session."""

import asyncio
import inspect
import json
from pathlib import Path
from typing import Any

import pytest

from hc.cli import build_server
from hc.core.clock import FakeClock
from hc.safety.tickets import TicketError
from hc.server import server as server_module
from hc.server.server import SessionEvent
from unit.safety.binding import BIND
from unit.safety.ticket_support import act, adecide, reference_verify, wire_message
from unit.server.support import until
from unit.server.test_hello import TOKEN, line


def run(coro: Any) -> None:
    asyncio.run(coro)


async def hello(path: Path) -> tuple[asyncio.StreamWriter, str]:
    reader, writer = await asyncio.open_unix_connection(str(path))
    writer.write(line())
    await writer.drain()
    reply = json.loads(await asyncio.wait_for(reader.readline(), 2))
    assert reply["type"] == "hello_ok"
    return writer, reply["body"]["ticket_key"]


async def ignore(message: Any) -> None:
    return None


def test_hello_key_mints_tickets_and_a_reconnect_rotates_it(short_tmp: Path) -> None:
    async def main() -> None:
        events: list[SessionEvent] = []
        server, wiring = build_server(short_tmp / "run", TOKEN, handler=ignore, clock=FakeClock(),
                                      on_session=events.append)  # fmt: skip
        await server.start()
        assert server.path is not None
        try:
            writer, k1 = await hello(server.path)
            a = act()
            old = wire_message(wiring.issuer.issue(await adecide(a), a, binding=BIND))
            assert reference_verify(k1, old)
            writer.close()
            await until(lambda: [e.kind for e in events] == ["authenticated", "disconnected"])
            b = act()
            with pytest.raises(TicketError):  # the key went with the session
                wiring.issuer.issue(await adecide(b), b, binding=BIND)
            writer2, k2 = await hello(server.path)
            assert k2 != k1
            assert not reference_verify(k2, old)
            c = act()
            assert reference_verify(k2, wire_message(wiring.issuer.issue(await adecide(c), c, binding=BIND)))
            writer2.close()
        finally:
            await server.close()

    run(main())


def test_server_never_imports_safety() -> None:
    source = inspect.getsource(server_module)
    assert "hc.safety" not in source and "TicketKeys" not in source
