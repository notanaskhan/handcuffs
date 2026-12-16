import Darwin
import Foundation

/// Plain AF_UNIX helpers (ADR 0004). Every socket gets `FD_CLOEXEC` (so a child process never inherits the
/// brain connection) and `SO_NOSIGPIPE` (a write to a closed peer returns EPIPE instead of killing us).
enum UnixSocket {
    /// `sockaddr_un.sun_path` is 104 bytes on macOS, including the terminating NUL.
    static let sunPathSize = MemoryLayout.size(ofValue: sockaddr_un().sun_path)

    /// `FD_CLOEXEC`, `SO_NOSIGPIPE` and optionally `O_NONBLOCK`. Idempotent.
    static func configure(_ fd: Int32, nonBlocking: Bool) throws(BridgeError) {
        let fdFlags = fcntl(fd, F_GETFD)
        guard fdFlags >= 0, fcntl(fd, F_SETFD, fdFlags | FD_CLOEXEC) == 0 else {
            throw .connectFailed(errno: errno)
        }
        // Skipped when already set (Connector sets it before connect): macOS refuses setsockopt with
        // EINVAL once the peer has hung up, which must not turn a busy brain into a fatal error.
        var on: Int32 = 0
        var length = socklen_t(MemoryLayout<Int32>.size)
        if getsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, &length) != 0 || on == 0 {
            on = 1
            guard setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, socklen_t(MemoryLayout<Int32>.size)) == 0
            else {
                throw .connectFailed(errno: errno)
            }
        }
        if nonBlocking {
            let flags = fcntl(fd, F_GETFL)
            guard flags >= 0, fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0 else {
                throw .connectFailed(errno: errno)
            }
        }
    }

    /// The address for `path`. Paths that don't fit are refused, never truncated.
    static func address(_ path: String) throws(BridgeError) -> sockaddr_un {
        let bytes = Array(path.utf8)
        guard !bytes.isEmpty, bytes.count < sunPathSize, !bytes.contains(0) else { throw .socketPathTooLong }
        var address = sockaddr_un()
        address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
        address.sun_family = sa_family_t(AF_UNIX)
        withUnsafeMutableBytes(of: &address.sun_path) { raw in
            raw.copyBytes(from: bytes)  // the rest stays zero, so sun_path is NUL-terminated
        }
        return address
    }

    /// A connected, configured (blocking) stream socket. Errors carry the errno for retry decisions.
    static func connect(path: String) throws(BridgeError) -> Int32 {
        var address = try address(path)
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { throw .connectFailed(errno: errno) }
        do {
            try configure(fd, nonBlocking: false)
        } catch {
            Darwin.close(fd)
            throw error
        }
        let result = withUnsafePointer(to: &address) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard result == 0 else {
            let code = errno
            Darwin.close(fd)
            throw .connectFailed(errno: code)
        }
        return fd
    }

    /// The pid of the process at the other end (`getsockopt(SOL_LOCAL, LOCAL_PEERPID)`, sys/un.h), or
    /// the errno if it can't be read (ENOTCONN once the peer has closed).
    static func peerPID(_ fd: Int32) -> Result<pid_t, BridgeError> {
        var pid: pid_t = 0
        var length = socklen_t(MemoryLayout<pid_t>.size)
        guard getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &pid, &length) == 0 else {
            return .failure(.socketError(errno: errno))
        }
        guard length == socklen_t(MemoryLayout<pid_t>.size) else { return .failure(.peerNotParent) }
        return .success(pid)
    }
}

/// Before anything is written, the socket's peer must be the expected process: the brain that spawned
/// us (`getppid()`), so a same-uid process that bound `brain.sock` first never sees the token
/// (ADR 0003 addendum, ADR 0004). Our parent must also still be that process: an orphaned client is
/// reparented to launchd (pid 1), whose sockets must never pass.
enum PeerCheck {
    static func verify(_ fd: Int32, expectedPID: pid_t, parentPID: pid_t) throws(BridgeError) {
        guard expectedPID > 1, parentPID == expectedPID else { throw .parentGone }
        switch UnixSocket.peerPID(fd) {
        case .success(let pid):
            guard pid == expectedPID, pid > 0 else { throw .peerNotParent }
        case .failure(.socketError(errno: ENOTCONN)):
            // The peer already closed (a busy brain drops extra connections): nobody to authenticate and
            // nothing was sent. Treated like EOF before hello, so the next attempt is checked again.
            throw .closedBeforeHello
        case .failure:
            throw .peerNotParent
        }
    }
}

/// Where the brain listens: `HC_SOCKET` if set (tests and dev), else
/// `~/Library/Application Support/handcuffs/run/brain.sock` (plan § 3).
public enum SocketPath {
    public static let overrideVariable = "HC_SOCKET"

    public static func resolve(
        environment: [String: String] = ProcessInfo.processInfo.environment,
        home: String = NSHomeDirectory()
    ) -> String {
        if let path = environment[overrideVariable], !path.isEmpty { return path }
        return home + "/Library/Application Support/handcuffs/run/brain.sock"
    }
}
