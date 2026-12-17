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

    public static func main() -> Never {
        main(handlers: { _ in { _ in } })
    }

    /// `handlers` runs once, after the token was taken (so before it nothing may start a thread), and
    /// returns the `onMessage` callback. Brain → client messages are held until the session is stored, so
    /// the callback can always `send` a reply.
    public static func main(handlers: (_ send: @escaping Sender) -> @Sendable (HCMessage) -> Void) -> Never {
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
        let callbackQueue = DispatchQueue(label: "handcuffs.client")
        callbackQueue.suspend()  // resumed once the bridge is stored, so a reply never finds it missing
        let options = BridgeOptions(
            expectedPID: getppid(), token: token, clock: ContinuousBridgeClock(),
            callbackQueue: callbackQueue,
            onMessage: handlers(send),
            onPeerLost: { reason in
                fputs("handcuffs client: \(reason)\n", stderr)
                exit(0)
            })
        let path = SocketPath.resolve()
        Task {
            do {
                let bridge = try await Bridge.open(path: path, options: options)
                session.withLock { $0 = bridge }
                callbackQueue.resume()
            } catch {
                fputs("handcuffs client: \(error)\n", stderr)
                exit(1)
            }
        }
        dispatchMain()
    }
}
