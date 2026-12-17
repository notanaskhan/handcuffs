/// Why the bridge could not start or send. Cases carry only fixed codes and errno values: never a raw
/// line, the session token or the ticket key, so errors are safe to print and log.
public enum BridgeError: Error, Sendable, Equatable, CustomStringConvertible {
    /// `HC_SESSION_TOKEN_FD` was not set: the brain did not start this client.
    case missingToken
    /// `HC_SESSION_TOKEN_FD` is not a descriptor number of 3 or more, or it can't be read.
    case badTokenFD
    /// The descriptor didn't hold 64 lowercase hex characters (plus an optional `\n`).
    case badToken
    /// `expectedPID` is 1 or less, or our parent is no longer `expectedPID` (the brain exited and we
    /// were orphaned). Fatal, never retried.
    case parentGone
    /// `LOCAL_PEERPID` did not match the expected (parent) pid, or could not be read. Nothing was sent.
    case peerNotParent
    /// The socket path is empty, contains NUL, or is 104 bytes or more (`sun_path`); never truncated.
    case socketPathTooLong
    /// `socket`, `connect` or socket setup failed with this errno.
    case connectFailed(errno: Int32)
    /// No session within the 10 s connect deadline.
    case connectTimeout
    /// The brain closed the connection before any reply (busy slot). `Bridge.open` retries this one.
    case closedBeforeHello
    /// `hello_err` with this code (`bad_token`, `malformed`, `internal`).
    case helloRejected(String)
    /// `hello_err version_mismatch`.
    case versionMismatch
    /// No reply within the hello timeout (2 s).
    case helloTimeout
    /// The first line was not a valid `hello_ok` / `hello_err`.
    case malformedReply
    /// The first message was valid but not `hello_ok` / `hello_err`.
    case unexpectedFirstMessage
    /// `send` before `hello_ok`.
    case notConnected
    /// The session is over (or `start` was already called): a Bridge is single-use.
    case closed
    /// The outgoing buffer would pass 8 MiB; the session was closed.
    case writeOverflow
    /// A read or write failed with this errno; the session was closed.
    case socketError(errno: Int32)
    /// The message type only flows brain → client.
    case wrongDirection
    /// The message failed schema validation on encode.
    case encodeFailed

    public var description: String {
        switch self {
        case .missingToken: "HC_SESSION_TOKEN_FD is missing"
        case .badTokenFD: "HC_SESSION_TOKEN_FD does not name a readable descriptor"
        case .badToken: "session token is not 64 lowercase hex characters"
        case .parentGone: "the brain that started this client is gone"
        case .peerNotParent: "socket peer is not the brain that started this client"
        case .socketPathTooLong: "socket path is empty, contains NUL or is too long for AF_UNIX"
        case .connectFailed(let code): "could not connect to the brain (errno \(code))"
        case .connectTimeout: "could not reach the brain within the connect deadline"
        case .closedBeforeHello: "brain closed the connection before replying"
        case .helloRejected(let code): "brain rejected hello: \(code)"
        case .versionMismatch: "brain rejected hello: protocol version mismatch"
        case .helloTimeout: "brain did not reply to hello in time"
        case .malformedReply: "brain sent a malformed reply to hello"
        case .unexpectedFirstMessage: "brain sent something other than hello_ok or hello_err first"
        case .notConnected: "not connected yet: hello_ok not received"
        case .closed: "session is closed"
        case .writeOverflow: "outgoing buffer full; session closed"
        case .socketError(let code): "socket error (errno \(code))"
        case .wrongDirection: "this message type only flows from the brain"
        case .encodeFailed: "message failed validation on encode"
        }
    }
}

/// Why an established session ended. Reported exactly once through `onPeerLost`.
public enum PeerLostReason: Sendable, Equatable, CustomStringConvertible {
    case eof
    case socketError(errno: Int32)
    /// A line over 4 MiB, or a partial line at EOF.
    case framing
    /// 16 bad lines in a row.
    case badLines
    /// The outgoing buffer would pass 8 MiB. Anything queued (even a `stop`) is lost: stop locally.
    case writeOverflow
    /// `close()` was called.
    case localClose
    /// More than 256 `onMessage` callbacks were waiting: the consumer can't keep up.
    case backlog
    /// F033: no brain `heartbeat` within `peerTimeout` (two missed), even after draining the socket.
    case heartbeatMissed

    public var description: String {
        switch self {
        case .eof: "brain closed the connection"
        case .socketError(let code): "socket error (errno \(code))"
        case .framing: "framing error"
        case .badLines: "too many bad lines in a row"
        case .writeOverflow: "outgoing buffer overflow"
        case .localClose: "closed locally"
        case .backlog: "message consumer fell too far behind"
        case .heartbeatMissed: "brain heartbeats missed"
        }
    }
}
