"""BrainServer: one authenticated client over a Unix socket, NDJSON both ways (plan.md section 3, ADR 0003).

Never logged: the token, ticket keys, message bodies, raw lines, or exception text (ValidationError echoes
input). Log records carry type names and reason codes only.

Liveness (F033, `hc.server.liveness`): once a client is authenticated the server sends a heartbeat every
0.5 s, and closes the connection with reason `heartbeat_missed` when no client heartbeat was read for 1 s
(time spent in the handler doesn't count). That close emits `disconnected` like any other.
"""

import asyncio
import contextlib
import json
import logging
import os
import secrets
import stat
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from hc.core.clock import Clock
from hc.server.hello import check_hello, hello_err, hello_ok
from hc.server.liveness import HEARTBEAT_INTERVAL_S, PEER_TIMEOUT_S, Liveness, Sleep, cancel
from hc.server.paths import RunDirError, bind_socket, clear_stale, lock_run_dir, socket_path, unlock_run_dir
from hc.server.peer import peer_uid
from hc.server.token import is_key
from hc.wire.codec import Hello, Message, Stop, dump, parse
from hc.wire.common import SESSION_AGENT
from hc.wire.directions import BRAIN_SESSION, CLIENT_SESSION
from hc.wire.outbox import TYPES as OUTBOX_TYPES
from hc.wire.outbox import ActOutbox
from hc.wire.session import StopBody

log = logging.getLogger("hc.server")
DisconnectReason = Literal["eof", "bad_lines", "oversize", "server_close", "peer_error", "heartbeat_missed"]
MAX_BAD_LINES = 16
PRE_HELLO_MAX = 64 * 1024
MAX_LINE = 4 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class SessionHandle:
    """The authenticated session, handed out with the `authenticated` event (F029): the session-level
    agent and the server's own `send` (which refuses once the session is gone)."""

    agent: str
    send: Callable[[Message], Awaitable[None]]
    # F035: the hello's capabilities (the brain mirrors `stop_tap`).
    capabilities: frozenset[str] = field(default=frozenset(), compare=False)
    # F136: the hello's minor and types (ArmExchange's peer check). Defaults can't arm; not part of equality.
    minor: int = field(default=0, compare=False)
    types: frozenset[str] = field(default=frozenset(), compare=False)


@dataclass(frozen=True, slots=True)
class SessionEvent:
    kind: Literal["authenticated", "disconnected", "refused"]  # refused: a test-build client (F049 W1)
    reason: DisconnectReason | None = None
    # Set on `authenticated` only. Not part of equality, so events still compare by kind and reason.
    handle: SessionHandle | None = field(default=None, compare=False, repr=False)


class NotConnected(RuntimeError):
    """No authenticated client: nothing was written."""


class WrongDirection(ValueError):
    """The brain sends only BRAIN_SESSION types after the handshake (hc/wire/directions.py, F136)."""


class _Oversize(Exception):
    pass


class BrainServer:
    def __init__(
        self,
        run_dir: Path,
        token: str,
        ticket_key_provider: Callable[[], str],
        *,
        handler: Callable[[Message], Awaitable[None]],
        clock: Clock,
        on_session: Callable[[SessionEvent], None] | None = None,
        hello_timeout_s: float = 2.0,
        handler_timeout_s: float = 1.0,
        peer_uid_reader: Callable[[Any], int | None] = peer_uid,
        heartbeat_interval_s: float = HEARTBEAT_INTERVAL_S,
        peer_timeout_s: float = PEER_TIMEOUT_S,
        sleep: Sleep = asyncio.sleep,
        outbox: ActOutbox | None = None,
        allow_test_client: bool = False,
    ) -> None:
        """`outbox` (F049): an `act` is written only if it is taken from it (built by the dispatcher, once).
        `allow_test_client` is for tools/live_harness only (guardrail): production refuses `test_harness`."""
        if not is_key(token):
            raise ValueError("session token must be 64 lowercase hex characters")
        self._run_dir, self._token, self._keys = Path(run_dir), token, ticket_key_provider
        self._handler, self._clock, self._on_session = handler, clock, on_session
        self._hello_timeout_s, self._handler_timeout_s = hello_timeout_s, handler_timeout_s
        self._peer_uid = peer_uid_reader
        self._interval_s, self._peer_timeout_s, self._sleep = heartbeat_interval_s, peer_timeout_s, sleep
        self.outbox = outbox if outbox is not None else ActOutbox()  # F049: the dispatcher's acts, sent once
        self._allow_test_client = allow_test_client is True
        self._live: Liveness | None = None
        self._server: asyncio.Server | None = None
        self._path: Path | None = None
        self._inode: tuple[int, int] | None = None
        self._lock: int | None = None  # the run dir's lock descriptor while started
        self._conn: asyncio.StreamWriter | None = None  # the one connection, authenticated or not
        self._task: asyncio.Task[None] | None = None
        self._authed = False
        self._closing = False

    @property
    def path(self) -> Path | None:
        return self._path

    async def start(self) -> None:
        # Batch A: the run dir's lock is held from before the stale check until close(), so two brains
        # started together can't both pass the check; the loser gets RunDirError and touches nothing.
        self._lock = lock_run_dir(self._run_dir)
        try:
            await self._listen(socket_path(self._run_dir))
        except BaseException:
            unlock_run_dir(self._lock)
            self._lock = None
            raise

    async def _listen(self, path: Path) -> None:
        clear_stale(path)
        old = os.umask(0o177)  # the socket is born 0600; start() runs before any threads exist
        try:
            sock = bind_socket(path)  # never unlinks what is there (asyncio's path= would)
        finally:
            os.umask(old)
        # Small limit until hello is done (a pre-auth client can't make us buffer 4 MiB); raised after.
        self._server = await asyncio.start_unix_server(self._accept, sock=sock, limit=PRE_HELLO_MAX)
        os.chmod(path, 0o600, follow_symlinks=os.chmod not in os.supports_follow_symlinks)
        info = os.lstat(path)
        if stat.S_IMODE(info.st_mode) != 0o600:
            raise RunDirError("socket mode could not be set to 0600")
        self._path, self._inode = path, (info.st_dev, info.st_ino)

    async def close(self) -> None:
        self._closing = True
        if self._server is not None:
            # Let the loop accept connections already queued in the kernel backlog, so close_clients() can
            # close them; a closed listener would otherwise leave such a client hanging without EOF.
            for _ in range(2):
                await asyncio.sleep(0)
            self._server.close()
            self._server.close_clients()  # 3.13+: also connections accepted but not yet handed to _accept
        if self._conn is not None:
            self._conn.close()
        task = self._task
        if task is not None and task is not asyncio.current_task():
            task.cancel()  # ends the session now: nothing buffered is dispatched after close()
            await asyncio.wait({task}, timeout=1.0)
        if self._server is not None:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(1.0):
                    await self._server.wait_closed()
        if self._path is not None and self._inode is not None:
            with contextlib.suppress(OSError):
                info = os.lstat(self._path)
                if (info.st_dev, info.st_ino) == self._inode:  # never remove a newer server's socket
                    os.unlink(self._path)
        if self._lock is not None:  # still ours: drop the run dir if empty, then let the next brain in
            with contextlib.suppress(OSError):
                os.rmdir(self._run_dir)
            unlock_run_dir(self._lock)
            self._lock = None

    async def send(self, message: Message) -> None:
        if self._conn is None or not self._authed or self._conn.is_closing():
            raise NotConnected("no authenticated client")
        if message.type not in BRAIN_SESSION:  # an allow-list (F136); hello replies go through _reply
            raise WrongDirection(f"the brain does not send {message.type}")
        if message.type in OUTBOX_TYPES and not self.outbox.take(message):
            raise WrongDirection("not issued")  # F048/F053: only a dispatcher act or bring_forward, once
        self._conn.write(dump(message).encode("utf-8"))
        await self._conn.drain()

    # --- connection lifecycle -------------------------------------------------------------------------

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._conn is not None or self._closing:
            await _shut(writer)  # one client at a time; nothing is read from the second
            return
        self._conn = writer
        self._task = asyncio.current_task()
        reason: DisconnectReason = "peer_error"
        beats: asyncio.Task[None] | None = None
        watch: asyncio.Task[None] | None = None
        try:
            if self._peer_uid(writer.get_extra_info("socket")) != os.getuid():
                return
            hello = await self._hello(reader, writer)
            if hello is None:
                return
            self._authed = True
            _raise_limit(reader, MAX_LINE)
            handle = SessionHandle(SESSION_AGENT, self.send, frozenset(hello.body.capabilities),
                                   minor=hello.body.minor, types=frozenset(hello.body.types))  # fmt: skip
            self._emit(SessionEvent("authenticated", handle=handle))
            live = self._live = Liveness(clock=self._clock, sleep=self._sleep, interval_s=self._interval_s,
                                         timeout_s=self._peer_timeout_s)  # fmt: skip
            beats = asyncio.ensure_future(live.send_loop(self.send))
            watch = asyncio.ensure_future(live.watch(writer.transport.abort))
            reason = await self._serve(reader)
            if live.missed:
                reason = "heartbeat_missed"
                log.info("client heartbeats missed")
        except asyncio.CancelledError:
            reason = "server_close"
            raise
        except Exception as err:  # never let asyncio log the exception (its text could hold anything)
            log.warning("connection failed: %s", type(err).__name__)
        finally:
            await cancel(beats, watch)
            self._live = None
            self.outbox.clear()  # F049: nothing built for this connection is ever sent on a later one
            if self._authed:
                self._emit(SessionEvent("disconnected", "server_close" if self._closing else reason))
            self._authed = False
            self._conn = None
            self._task = None
            await _shut(writer)

    async def _hello(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> Hello | None:
        try:
            async with asyncio.timeout(self._hello_timeout_s):
                line = await _read_line(reader, PRE_HELLO_MAX)
        except TimeoutError:
            return None
        except _Oversize:
            await self._reply(writer, hello_err("malformed", self._clock.monotonic_ns()))
            return None
        if line is None:
            return None
        result = check_hello(line, self._token, allow_test_client=self._allow_test_client)
        if isinstance(result, str):
            log.info("hello refused: %s", result)
            if result == "test_client" and self._on_session is not None:
                self._on_session(SessionEvent("refused"))
            await self._reply(writer, hello_err(result, self._clock.monotonic_ns()))
            return None
        try:
            key = self._keys()
        except Exception:
            key = None
        if not is_key(key):
            log.warning("hello refused: ticket key provider failed")
            await self._reply(writer, hello_err("internal", self._clock.monotonic_ns()))
            return None
        assert isinstance(key, str)
        await self._reply(writer, hello_ok(key, self._clock.monotonic_ns()))
        return result

    async def _serve(self, reader: asyncio.StreamReader) -> DisconnectReason:
        bad = 0
        while True:
            try:
                line = await _read_line(reader, MAX_LINE)
            except _Oversize:
                return "oversize"
            except ConnectionError, OSError:
                return "peer_error"
            if line is None:
                return "eof"
            message = _parse(line)
            if message is None:
                if _is_stop(line) and not self._closing:  # F034: the kill switch never needs a valid body
                    await self._dispatch_live(_fallback_stop(self._clock.monotonic_ns()))
                bad += 1
                if bad >= MAX_BAD_LINES:
                    return "bad_lines"
                continue
            bad = 0
            if self._closing:
                return "server_close"
            if self._live is not None and message.type == "heartbeat":
                self._live.beat()
            await self._dispatch_live(message)

    async def _dispatch_live(self, message: Message) -> None:
        """`_dispatch`, with the handler's time kept out of the client's silence (F033)."""
        live = self._live
        if live is not None:
            live.pause()
        try:
            await self._dispatch(message)
        finally:
            if live is not None:
                live.resume()

    async def _dispatch(self, message: Message) -> None:
        try:
            async with asyncio.timeout(self._handler_timeout_s):
                await self._handler(message)
        except TimeoutError:
            log.warning("handler timeout for %s", message.type)
        except Exception as err:
            log.warning("handler raised %s for %s", type(err).__name__, message.type)

    async def _reply(self, writer: asyncio.StreamWriter, message: Message) -> None:
        with contextlib.suppress(ConnectionError, OSError):
            writer.write(dump(message).encode("utf-8"))
            await writer.drain()

    def _emit(self, event: SessionEvent) -> None:
        if self._on_session is None:
            return
        try:
            self._on_session(event)
        except Exception as err:
            log.warning("session hook raised %s", type(err).__name__)


def _is_stop(line: bytes) -> bool:
    """A line that failed validation but is a JSON object whose type is exactly "stop" (F034 security review:
    it still stops, as `button`, and still counts as a bad line)."""
    try:
        data = json.loads(line)
    except ValueError, RecursionError:  # nesting too deep to decode: one bad line, never a teardown
        return False
    return isinstance(data, dict) and data.get("type") == "stop"


def _fallback_stop(ts_ns: int) -> Stop:
    return Stop(v=1, id=f"msg_{secrets.token_hex(12)}", agent=SESSION_AGENT, ts_ns=ts_ns, type="stop",
                body=StopBody(source="button"))  # fmt: skip


def _parse(line: bytes) -> Message | None:
    try:
        message = parse(line.decode("utf-8"))
    except ValueError:  # bad UTF-8, WireDecodeError, ValidationError: dropped, never logged
        return None
    return message if message.type in CLIENT_SESSION else None


async def _read_line(reader: asyncio.StreamReader, cap: int) -> bytes | None:
    """One complete line (with its newline), None at EOF (a partial last line is discarded)."""
    try:
        line = await reader.readuntil(b"\n")
    except asyncio.IncompleteReadError:
        return None
    except asyncio.LimitOverrunError:
        raise _Oversize from None
    if len(line) > cap:
        raise _Oversize
    return line


def _raise_limit(reader: asyncio.StreamReader, limit: int) -> None:
    """StreamReader has no public setter for its line limit; the attribute is stable across 3.8-3.14."""
    setattr(reader, "_limit", limit)  # noqa: B010


async def _shut(writer: asyncio.StreamWriter) -> None:
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
