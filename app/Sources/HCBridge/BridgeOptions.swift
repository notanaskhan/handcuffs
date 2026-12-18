import Darwin
import Dispatch
import HCProtocol

/// Everything a `Bridge` needs besides its socket. `expectedPID` has no default: the peer check always
/// runs (production passes `getppid()`).
public struct BridgeOptions: Sendable {
    public var expectedPID: pid_t
    /// Our current parent, read at check time. Must still equal `expectedPID`. Injected only by tests.
    public var parentPID: @Sendable () -> pid_t = { getppid() }
    public var token: SessionToken
    public var clock: any BridgeClock
    /// `onMessage` and `onPeerLost` run here, never on the bridge's own queue.
    public var callbackQueue: DispatchQueue
    /// Brain → client messages only, after `hello_ok`.
    public var onMessage: @Sendable (HCMessage) -> Void
    /// Fires exactly once when an established session ends. Not called if `start` fails (that throws).
    public var onPeerLost: @Sendable (PeerLostReason) -> Void
    /// The heartbeat `tap` value, polled for every heartbeat (F035: the client's stop tap monitor).
    public var tap: @Sendable () -> TapState? = { .absent }
    /// The hello's `capabilities`, read once when the hello is built (F035: `stop_tap` while the tap is ok).
    public var capabilities: @Sendable () -> [ClientCapability] = { [] }
    /// F102: the hello's `permissions.microphone`, read once when the hello is built (status only, never a
    /// prompt; the client's real record permission).
    public var microphone: @Sendable () -> PermissionState = { .notDetermined }
    public var clientVersion = "0.0.0"
    public var helloTimeout: Duration = .seconds(2)
    public var heartbeatInterval: Duration = .milliseconds(500)
    /// F033: two missed brain heartbeats. No brain `heartbeat` for this long ends the session with
    /// `onPeerLost(.heartbeatMissed)`. There is no "off"; production never sets it (static scan).
    public var peerTimeout: Duration = .seconds(1)

    public init(
        expectedPID: pid_t, token: SessionToken, clock: any BridgeClock, callbackQueue: DispatchQueue,
        onMessage: @escaping @Sendable (HCMessage) -> Void,
        onPeerLost: @escaping @Sendable (PeerLostReason) -> Void
    ) {
        self.expectedPID = expectedPID
        self.token = token
        self.clock = clock
        self.callbackQueue = callbackQueue
        self.onMessage = onMessage
        self.onPeerLost = onPeerLost
    }
}

extension Bridge {
    /// Types the brain may send after `hello_ok`: its wire set minus the handshake (F136). Anything else is
    /// a bad line.
    public static let brainToClient = HCMessageType.brainToClient.subtracting(HCMessageType.handshake)
    /// Types `send` accepts after `hello_ok` (the brain server's CLIENT_SESSION set, F136).
    public static let clientToBrain = HCMessageType.clientToBrain.subtracting(HCMessageType.handshake)
    public static let maxOutputBytes = 8 * 1024 * 1024
    public static let maxBadLines = 16
    /// Undelivered `onMessage` callbacks allowed before the session closes with `.backlog`.
    public static let maxInFlightCallbacks = 256
    /// F033: the most reads (64 KiB each) the watchdog takes from the socket before it rechecks.
    public static let maxDrainReads = 16
}
