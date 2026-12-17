"""A tiny in-process HTTP/1.1 server on a Unix socket (F090 rev 2 item 2), for tests and the L1 bench.

It counts accepted connections, so keep-alive is measured on a real `httpx.AsyncHTTPTransport(uds=…)`
rather than assumed. Only what the provider adapters need: a request line, headers, a Content-Length body;
replies with a Content-Length body or a chunked stream (server-sent events), optionally slowed, held or
dropped. The socket lives under the test's temp dir, which the offline guard allows; nothing else listens.
"""

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Seen:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes
    conn: int  # which accepted connection carried it (1-based)


@dataclass
class Reply:
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    chunks: list[bytes] = field(default_factory=list)
    chunked: bool = False  # Transfer-Encoding: chunked (a stream) instead of Content-Length
    gap_s: float = 0.0  # pause before each chunk
    hold: asyncio.Event | None = None  # wait for this before sending anything
    delay_s: float = 0.0  # then wait this long before the status line
    drop: bool = False  # close the connection without answering


Handler = Callable[[Seen], Reply]
SSE = {"content-type": "text/event-stream"}


def head_ok(seen: Seen) -> Reply:
    return Reply(404, {"content-type": "text/plain"})


class UDSServer:
    """`async with UDSServer(path, respond) as server:` — `server.accepts` counts connections."""

    def __init__(self, path: Path, respond: Handler) -> None:
        self.path = path
        self.respond = respond
        self.accepts = 0
        self.open = 0
        self.seen: list[Seen] = []
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    async def __aenter__(self) -> UDSServer:
        self._server = await asyncio.start_unix_server(self._conn, path=str(self.path))
        return self

    async def __aexit__(self, *exc: object) -> None:
        assert self._server is not None
        self._server.close()
        for writer in list(self._writers):
            writer.close()
        await self._server.wait_closed()

    def methods(self) -> list[str]:
        return [s.method for s in self.seen]

    async def _conn(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.accepts += 1
        self.open += 1
        conn = self.accepts
        self._writers.add(writer)
        try:
            while await self._one(reader, writer, conn):
                pass
        except ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError:
            pass
        finally:
            self.open -= 1
            self._writers.discard(writer)
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    async def _one(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, conn: int) -> bool:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError:
            return False  # the client closed an idle connection
        lines = head.decode("latin-1").split("\r\n")
        method, path, _ = lines[0].split(" ", 2)
        headers = {}
        for line in lines[1:]:
            if line:
                name, value = line.split(":", 1)
                headers[name.strip().lower()] = value.strip()
        body = await reader.readexactly(int(headers.get("content-length", "0")))
        seen = Seen(method, path, headers, body, conn)
        self.seen.append(seen)
        reply = self.respond(seen)
        if reply.hold is not None:
            await reply.hold.wait()
        if reply.delay_s:
            await asyncio.sleep(reply.delay_s)
        if reply.drop:
            return False
        await self._write(writer, method, reply)
        return True

    async def _write(self, writer: asyncio.StreamWriter, method: str, reply: Reply) -> None:
        payload = b"".join(reply.chunks)
        fields = {**reply.headers}
        if reply.chunked:
            fields["transfer-encoding"] = "chunked"
        else:
            fields["content-length"] = str(len(payload))
        head = f"HTTP/1.1 {reply.status} X\r\n" + "".join(f"{k}: {v}\r\n" for k, v in fields.items())
        writer.write(head.encode("latin-1") + b"\r\n")
        await writer.drain()
        if method == "HEAD":
            return
        if not reply.chunked:
            writer.write(payload)
            await writer.drain()
            return
        for chunk in reply.chunks:
            if reply.gap_s:
                await asyncio.sleep(reply.gap_s)
            writer.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
            await writer.drain()
        writer.write(b"0\r\n\r\n")
        await writer.drain()
