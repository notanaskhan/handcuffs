import Darwin

/// Connect-and-handshake retries: 50 ms doubling to 1 s, until a 10 s deadline on the injected clock.
/// Retried: the socket isn't there or isn't listening yet, and a brain that closes the connection without
/// a reply (its one slot is busy). Never retried: `hello_err`, a malformed reply, the hello timeout, a
/// failed peer check or a bad path.
public enum Connector {
    public static let firstDelay: Duration = .milliseconds(50)
    public static let maxDelay: Duration = .seconds(1)
    public static let deadline: Duration = .seconds(10)

    static let retryableErrnos: Set<Int32> = [ENOENT, ECONNREFUSED, EAGAIN, EINTR, ECONNRESET]

    static func isRetryable(_ error: BridgeError) -> Bool {
        switch error {
        case .closedBeforeHello: true
        case .connectFailed(let code): retryableErrnos.contains(code)
        default: false
        }
    }

    /// Runs `attempt` until it succeeds, throws something not retryable, or the deadline passes. The last
    /// wait is shortened to end exactly at the deadline, then one final attempt is made.
    static func retrying<T>(
        clock: any BridgeClock, deadline: Duration = deadline,
        _ attempt: () async throws(BridgeError) -> T
    ) async throws(BridgeError) -> T {
        let end = clock.now + deadline
        var delay = firstDelay
        while true {
            do {
                return try await attempt()
            } catch {
                guard isRetryable(error) else { throw error }
            }
            let now = clock.now
            guard now < end else { throw .connectTimeout }
            guard !Task.isCancelled else { throw .closed }
            await clock.sleep(until: min(now + delay, end))
            delay = min(delay * 2, maxDelay)
        }
    }
}

extension Bridge {
    /// Connects to `path`, checks the peer pid, and completes the hello, retrying as `Connector` describes.
    /// Each attempt is a fresh socket and a fresh `Bridge`, peer-checked before anything is written.
    public static func open(path: String, options: BridgeOptions) async throws(BridgeError) -> Bridge {
        _ = try UnixSocket.address(path)  // a path that can't fit is refused up front, never truncated
        return try await Connector.retrying(clock: options.clock) { () async throws(BridgeError) -> Bridge in
            let fd = try UnixSocket.connect(path: path)
            let bridge = Bridge(connectedFD: fd, options: options)
            try await bridge.start()
            return bridge
        }
    }
}
