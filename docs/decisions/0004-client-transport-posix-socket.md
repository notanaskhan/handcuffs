# 0004 — Client transport: plain POSIX AF_UNIX socket, not NWConnection

**Status:** accepted (F021, 2026-12-16)

**Context.** Plan § 3 names `NWConnection` (`NWEndpoint.unix(path:)`) for the client side of the brain socket. The F020 security review (ADR 0003 addendum) requires the client to verify, **before it sends the token**, that the socket's peer is the brain that spawned it: a same-uid process could bind `brain.sock` first and pose as the brain to a client that holds Accessibility and Input grants. That check needs the socket's file descriptor (`getsockopt(SOL_LOCAL, LOCAL_PEERPID)`). `NWConnection` doesn't expose the descriptor or the peer pid (the Network module's Swift interface in the macOS 15.5 SDK has no file-descriptor accessor), so it can't make the check.

**Decision.** `HCBridge` (Foundation/Darwin only, no packages) uses:
- `socket(AF_UNIX, SOCK_STREAM)` + `connect` with a `sockaddr_un` built by hand. A path of 104 bytes or more (`sun_path` is `char[104]` incl. NUL, `sys/un.h`), an empty path or one with NUL is refused with `.socketPathTooLong`, never truncated.
- `FD_CLOEXEC` (`fcntl(F_SETFD)`) on every socket, so a child process never inherits the brain connection; `SO_NOSIGPIPE` (`sys/socket.h`, Apple extension) so a write to a closed peer returns `EPIPE` instead of killing the client; `O_NONBLOCK` once the Bridge owns it. macOS has no `SOCK_CLOEXEC`, so there is a short window between `socket` and `fcntl`; the client spawns no subprocesses at that point.
- **Peer check:** `getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID)` must equal `getppid()` (injected in tests) before a single byte is written. Mismatch or read failure is fatal (`.peerNotParent`). One exception: `ENOTCONN` means the peer already hung up (the F020 server closes extra connections without reading); nothing was sent and nobody is there to authenticate, so it is treated like EOF before `hello` and retried, and the next connection is checked again.
- One serial `DispatchQueue` owns all state. A `DispatchSourceRead` feeds a `LineFramer` (4 MiB cap counting `\n`); a `DispatchSourceWrite` drains an outgoing buffer on `EAGAIN`. The fd is closed in the cancel handlers, after both sources are cancelled. `send(_:)` is callable from any thread; callbacks go to a caller-provided queue.
- **The outgoing buffer is capped at 8 MiB. Overflowing it closes the session, so a `stop` queued behind it is lost.** The caller treats that close as peer lost and stops locally (F034/F035).
- Retry (50 ms doubling to 1 s, 10 s deadline, injected clock) only when the socket isn't there or listening yet (`ENOENT`, `ECONNREFUSED`, `EAGAIN`, `EINTR`, `ECONNRESET` on connect) or when the brain hangs up with no reply before `hello_ok` (EOF, `EPIPE`/`ECONNRESET` on the hello write, `ENOTCONN` on the peer check). `hello_err`, a malformed first line, the 2 s hello timeout and a failed peer check are fatal with no retry.
- The token is read from `HC_SESSION_TOKEN` and `unsetenv`'d first thing in `main`, before any thread exists, because POSIX says `unsetenv` need not be thread-safe. Token and ticket key live in `RedactedSecret` (redacted `description`, `debugDescription` and `Mirror`). `BridgeError` / `PeerLostReason` carry only fixed codes and errno values.

**Why no inherited descriptor yet.** Today the brain spawns the client with a socket path. F029 may switch to an inherited `socketpair` end, which removes squatting entirely (no filesystem name to bind first); `Bridge(connectedFD:)` already accepts a connected fd and still runs the peer check. `getppid()` assumes the brain is our parent: true for the brain-spawned client (Phases 1–3). The Phase 4 menu-bar launcher, where the client may start first, needs another binding: an inherited fd, or `LOCAL_PEERTOKEN` audit tokens checked against the brain's code signature.

**Consequences.** ~400 lines of socket code we own instead of a framework; full control over the peer check, buffer bounds and signal behaviour. Missed brain heartbeats are not yet detected (the brain doesn't send them yet); EOF and socket errors are.

**Links (checked 2026-12-16).**
- unix(4) / `LOCAL_PEERCRED`, `LOCAL_PEERPID`: macOS `man 4 unix`; `MacOSX15.5.sdk/usr/include/sys/un.h` (`SOL_LOCAL` 0, `LOCAL_PEERPID` 0x002, `LOCAL_PEERTOKEN` 0x006, `sun_path[104]`) · https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/getsockopt.2.html
- `SO_NOSIGPIPE`: `sys/socket.h` (0x1022, "No SIGPIPE on EPIPE") · https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/setsockopt.2.html
- `FD_CLOEXEC`: https://pubs.opengroup.org/onlinepubs/9799919799/functions/fcntl.html
- `socketpair` (tests): https://pubs.opengroup.org/onlinepubs/9799919799/functions/socketpair.html
- `unsetenv` ("need not be thread-safe"): https://pubs.opengroup.org/onlinepubs/9799919799/functions/unsetenv.html
- `DispatchSourceRead` / `DispatchSourceWrite` (`makeReadSource(fileDescriptor:queue:)`, cancel handler closes the fd): https://developer.apple.com/documentation/dispatch/dispatchsourceread · https://developer.apple.com/documentation/dispatch/dispatchsourcewrite
- `NWConnection`: https://developer.apple.com/documentation/network/nwconnection
- `ContinuousClock`: https://developer.apple.com/documentation/swift/continuousclock
