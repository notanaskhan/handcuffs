import Darwin
import Dispatch
import Synchronization

/// The `hc-client` entry point. For now: take the token, connect, keep the session up until the brain
/// goes away. Later features add the tap, capture and the action executor.
public enum HCClient {
    public static let missingTokenText =
        "handcuffs client: HC_SESSION_TOKEN_FD is missing; the brain must start the client\n"
    public static let badTokenText =
        "handcuffs client: no valid session token on HC_SESSION_TOKEN_FD; the brain must start the client\n"

    private static let session = Mutex<Bridge?>(nil)

    public static func main() -> Never {
        // First, before any thread exists: unsetenv is not thread-safe.
        let token: SessionToken
        do {
            token = try SessionToken.take()
        } catch {
            fputs(error == .missingToken ? missingTokenText : badTokenText, stderr)
            exit(2)
        }
        let options = BridgeOptions(
            expectedPID: getppid(), token: token, clock: ContinuousBridgeClock(),
            callbackQueue: DispatchQueue(label: "handcuffs.client"),
            onMessage: { _ in },
            onPeerLost: { reason in
                fputs("handcuffs client: \(reason)\n", stderr)
                exit(0)
            })
        let path = SocketPath.resolve()
        Task {
            do {
                let bridge = try await Bridge.open(path: path, options: options)
                session.withLock { $0 = bridge }
            } catch {
                fputs("handcuffs client: \(error)\n", stderr)
                exit(1)
            }
        }
        dispatchMain()
    }
}
