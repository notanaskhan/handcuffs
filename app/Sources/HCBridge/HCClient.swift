import Darwin
import Dispatch
import HCProtocol
import Synchronization

/// The `hc-client` process entry: take the token, connect, keep the session up until the brain goes away.
/// The session's handlers come from the caller (the HCClient target, F029); later features add the tap,
/// capture and the action executor there.
public enum HCClient {
    public static let missingTokenText =
        "handcuffs client: HC_SESSION_TOKEN_FD is missing; the brain must start the client\n"
    public static let badTokenText =
        "handcuffs client: no valid session token on HC_SESSION_TOKEN_FD; the brain must start the client\n"

    /// Queues a client → brain message on the live session; false when there is none or it failed.
    public typealias Sender = @Sendable (HCMessage) -> Bool

    private static let session = Mutex<Bridge?>(nil)
    private static let parker = Mutex<(@Sendable () -> Never)?>(nil)
    /// The queue `onMessage` and `onPeerLost` run on.
    public static let callbackQueueLabel = "handcuffs.client"

    public static func main() -> Never {
        main(handlers: { _ in SessionHandlers(onMessage: { _ in }) })
    }

    /// F049: the current session's gate ticket key (nil before `hello_ok` and after close), for the act
    /// path's `TicketVerifier`. Read on every verify; never cached or logged.
    /// ADR 0088: bytes the current session has queued but not yet written (0 without a session), so the
    /// cloud audio sender can hold off and never crowd out heartbeats.
    public static func backlogBytes() -> Int {
        session.withLock { $0 }?.backlogBytes() ?? 0
    }

    public static func ticketKey() -> RedactedSecret? {
        session.withLock { $0 }?.ticketKey()
    }

    /// `handlers` runs once, after the token was taken (so before it nothing may start a thread), and
    /// returns the session's callbacks. Brain → client messages are held until the session is stored, so
    /// the callback can always `send` a reply. `onPeerLost` owns what happens when the session ends (F033:
    /// stop, release, exit); `onStarted` gets a closure that closes the stored session.
    /// F069: `handlers` runs on the calling (main) thread before the bridge task is created; then the main
    /// thread is parked: `dispatchMain()`, or what `park(with:)` set (the client's AppKit loop, ADR 0049).
    public static func main(handlers: (_ send: @escaping Sender) -> SessionHandlers) -> Never {
        // First, before any thread exists: unsetenv is not thread-safe.
        let token: SessionToken
        do {
            token = try SessionToken.take()
        } catch {
            fputs(error == .missingToken ? missingTokenText : badTokenText, stderr)
            exit(2)
        }
        let send: Sender = { message in
            guard let bridge = session.withLock({ $0 }) else { return false }
            do {
                try bridge.send(message)
                return true
            } catch {
                return false
            }
        }
        let callbackQueue = DispatchQueue(label: callbackQueueLabel)
        callbackQueue.suspend()  // resumed once the bridge is stored, so a reply never finds it missing
        let made = handlers(send)
        var options = BridgeOptions(
            expectedPID: getppid(), token: token, clock: ContinuousBridgeClock(),
            callbackQueue: callbackQueue, onMessage: made.onMessage, onPeerLost: made.onPeerLost)
        made.apply(to: &options)
        let path = SocketPath.resolve()
        Task {
            do {
                let bridge = try await Bridge.open(path: path, options: options)
                session.withLock { $0 = bridge }
                made.onStarted({ bridge.close() })
                callbackQueue.resume()
            } catch {
                fputs("handcuffs client: \(error)\n", stderr)
                exit(1)
            }
        }
        if let park = parker.withLock({ $0 }) { park() }
        dispatchMain()
    }

    /// F069 (ADR 0049): what holds the main thread once the session is set up. Set before `main`.
    public static func park(with park: @escaping @Sendable () -> Never) {
        parker.withLock { $0 = park }
    }
}

/// What the client does with its one session (F029, F033).
public struct SessionHandlers: Sendable {
    public var onMessage: @Sendable (HCMessage) -> Void
    /// Fires once when an established session ends. The default prints the reason and exits 0.
    public var onPeerLost: @Sendable (PeerLostReason) -> Void
    /// Called once the session is stored, with a closure that closes it (idempotent).
    public var onStarted: @Sendable (_ close: @escaping @Sendable () -> Void) -> Void
    /// F035: the heartbeat's `tap` (polled every beat) and the hello's `capabilities`.
    public var tap: @Sendable () -> TapState?
    public var capabilities: @Sendable () -> [ClientCapability]
    /// F102: the hello's microphone permission (status only).
    public var microphone: @Sendable () -> PermissionState

    public init(
        onMessage: @escaping @Sendable (HCMessage) -> Void,
        onPeerLost: @escaping @Sendable (PeerLostReason) -> Void = { reason in
            fputs("handcuffs client: \(reason)\n", stderr)
            exit(0)
        },
        onStarted: @escaping @Sendable (_ close: @escaping @Sendable () -> Void) -> Void = { _ in },
        tap: @escaping @Sendable () -> TapState? = { .absent },
        capabilities: @escaping @Sendable () -> [ClientCapability] = { [] },
        microphone: @escaping @Sendable () -> PermissionState = { .notDetermined }
    ) {
        self.onMessage = onMessage
        self.onPeerLost = onPeerLost
        self.onStarted = onStarted
        self.tap = tap
        self.capabilities = capabilities
        self.microphone = microphone
    }

    /// Copies the tap and capability providers into the bridge's options.
    public func apply(to options: inout BridgeOptions) {
        options.tap = tap
        options.capabilities = capabilities
        options.microphone = microphone
    }
}
