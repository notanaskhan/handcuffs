/// F102 (protocol v1.7, ADR 0043): the push-to-talk relay between brain and client. Closed enums only: no text,
/// no live, arm or confirm field. The utterance id is minted by the menu-bar app and travels unchanged.
public enum ListenOp: String, Codable, Sendable, CaseIterable {
    case start, end, cancel
}

public struct ListenBody: Codable, Sendable, Equatable {
    public var utteranceId: String
    public var op: ListenOp
    /// ADR 0088 (v1.23): on `start`, stream this utterance's audio for cloud speech; false otherwise.
    public var stream: Bool

    public init(utteranceId: String, op: ListenOp, stream: Bool = false) {
        self.utteranceId = utteranceId
        self.op = op
        self.stream = stream
    }
}

/// Where an utterance is. `listening`, `finishing` and `maxDuration` are not terminal: after `maxDuration` the
/// final transcript still follows, then `finished`. Every id gets exactly one terminal state.
public enum ListenState: String, Codable, Sendable, CaseIterable {
    case listening, finishing
    case maxDuration = "max_duration"
    case finished, cancelled, stopped
    case timedOut = "timed_out"
    case speechFailed = "speech_failed"
    case audioFailed = "audio_failed"
    case refused

    public var isTerminal: Bool {
        switch self {
        case .listening, .finishing, .maxDuration: false
        default: true
        }
    }
}

public enum ListenRefusalReason: String, Codable, Sendable, CaseIterable {
    case stopped
    case privateModeInvalid = "private_mode_invalid"
    case busy
    case microphoneDenied = "microphone_denied"
    case microphoneNotDetermined = "microphone_not_determined"
    case sttAssetsNotInstalled = "stt_assets_not_installed"
    case sttAssetsDownloading = "stt_assets_downloading"
    case sttLocaleUnsupported = "stt_locale_unsupported"
    case sttDeviceUnsupported = "stt_device_unsupported"
    case speechFailed = "speech_failed"
    case audioFailed = "audio_failed"
}

/// ADR 0083 (v1.20): how the client's microphone hears the Mac's own sound: voice processing on (`cancelled`)
/// or the raw microphone. Closed; never text.
public enum ListenEcho: String, Codable, Sendable, CaseIterable {
    case cancelled, raw
}

public struct ListenStatusBody: Codable, Sendable, Equatable {
    public var utteranceId: String
    public var state: ListenState
    /// Non-nil iff `state == .refused` (the schema enforces it).
    @Nullable public var reason: ListenRefusalReason?
    /// ADR 0083: the client sets it on `listening` (again when it changes mid-utterance); null otherwise.
    @Nullable public var echo: ListenEcho?

    public init(
        utteranceId: String, state: ListenState, reason: ListenRefusalReason?, echo: ListenEcho? = nil
    ) {
        self.utteranceId = utteranceId
        self.state = state
        self.reason = reason
        self.echo = echo
    }
}
