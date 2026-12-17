// Session-level bodies (defs.schema.json): hello, hello_ok, hello_err, heartbeat, arm, disarm, stop,
// stopped, transcript. Keys are camelCase here and snake_case on the wire (coder key strategies).

public enum PermissionState: String, Codable, Sendable {
    case granted, denied
    case notDetermined = "not_determined"
}

public enum ClientCapability: String, Codable, Sendable, CaseIterable {
    case ax, image, input, overlay
    case stopTap = "stop_tap"
    case onDeviceStt = "on_device_stt"
    /// F049 Rev 3 W1: only a client built with -D HC_LIVE_HARNESS says this; production brains refuse it.
    case testHarness = "test_harness"
}

public struct Permissions: Codable, Sendable, Equatable {
    public var accessibility: PermissionState
    public var screenRecording: PermissionState
    public var inputMonitoring: PermissionState
    public var microphone: PermissionState

    public init(
        accessibility: PermissionState, screenRecording: PermissionState, inputMonitoring: PermissionState,
        microphone: PermissionState
    ) {
        self.accessibility = accessibility
        self.screenRecording = screenRecording
        self.inputMonitoring = inputMonitoring
        self.microphone = microphone
    }
}

/// Carries the session token: never log it.
public struct HelloBody: Codable, Sendable, Equatable {
    public var token: String
    public var clientVersion: String
    public var minor: Int
    public var types: [HCMessageType]
    public var permissions: Permissions
    public var capabilities: [ClientCapability]

    public init(
        token: String, clientVersion: String, minor: Int, types: [HCMessageType], permissions: Permissions,
        capabilities: [ClientCapability]
    ) {
        self.token = token
        self.clientVersion = clientVersion
        self.minor = minor
        self.types = types
        self.permissions = permissions
        self.capabilities = capabilities
    }
}

/// Carries the ticket key: never log it.
public struct HelloOkBody: Codable, Sendable, Equatable {
    public var brainVersion: String
    public var minor: Int
    public var types: [HCMessageType]
    public var ticketKey: String
}

public enum HelloErrCode: String, Codable, Sendable {
    case versionMismatch = "version_mismatch"
    case badToken = "bad_token"
    case malformed, `internal`
    case testClient = "test_client"
}

public struct HelloErrBody: Codable, Sendable, Equatable {
    public var code: HelloErrCode
    public var message: String
}

public enum TapState: String, Codable, Sendable {
    case ok, unhealthy, absent
}

public struct HeartbeatBody: Codable, Sendable, Equatable {
    public var seq: Int64
    @Nullable public var tap: TapState?

    public init(seq: Int64, tap: TapState?) {
        self.seq = seq
        self.tap = tap
    }
}

public struct ArmBody: Codable, Sendable, Equatable {
    public init() {}
}

public enum DisarmReason: String, Codable, Sendable {
    case user, stop, quit, error
}

public struct DisarmBody: Codable, Sendable, Equatable {
    public var reason: DisarmReason
}

/// The client's answer to `arm` (F136): armed, or refused with a closed reason (never free text).
public enum ArmStatus: String, Codable, Sendable {
    case armed, refused
}

public enum ArmRefusalReason: String, Codable, Sendable {
    case stopTapUnhealthy = "stop_tap_unhealthy"
    case secureInput = "secure_input"
    case stopped
    case notTrusted = "not_trusted"
    case unavailable
}

public struct ArmResultBody: Codable, Sendable, Equatable {
    /// The envelope id of the `arm` this answers.
    public var replyTo: String
    public var status: ArmStatus
    /// Non-nil iff `status == .refused` (the schema enforces it).
    @Nullable public var reason: ArmRefusalReason?

    public init(replyTo: String, status: ArmStatus, reason: ArmRefusalReason?) {
        self.replyTo = replyTo
        self.status = status
        self.reason = reason
    }
}

public enum StopSource: String, Codable, Sendable {
    case gesture, button, signal
    case peerLost = "peer_lost"
    case permissionLost = "permission_lost"
}

public struct StopBody: Codable, Sendable, Equatable {
    public var source: StopSource

    public init(source: StopSource) {
        self.source = source
    }
}

public struct StoppedBody: Codable, Sendable, Equatable {
    public var cancelled: Int64
}

public struct TranscriptBody: Codable, Sendable, Equatable {
    public var utteranceId: String
    public var isFinal: Bool
    public var text: String
    @Nullable public var confidencePct: Int?
    public var audioEndUs: Int64

    public init(utteranceId: String, isFinal: Bool, text: String, confidencePct: Int?, audioEndUs: Int64) {
        self.utteranceId = utteranceId
        self.isFinal = isFinal
        self.text = text
        self.confidencePct = confidencePct
        self.audioEndUs = audioEndUs
    }
}
