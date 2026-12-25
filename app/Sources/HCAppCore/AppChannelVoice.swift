import Foundation
import HCProtocol

/// F102 (app channel v1.2, ADR 0043): push-to-talk on the app channel. The app sends `listen` (start with the
/// target app, end, cancel) for an utterance id it minted; the brain answers with `mic` (the client's state for
/// that id, or the brain's own refusal) and `heard` (the user's own transcript: partials, then one final).
/// `heard.text` is the only free text the brain sends the app: untrusted, shown only through `AppText.sanitise`,
/// cleaned again by `TaskInput` before it can become a task. No live, arm, consent or confirm field anywhere.
extension AppChannelCodec {
    public static let heardMax = 4000

    public enum ListenOp: String, Sendable, Equatable, CaseIterable {
        case start, end, cancel
    }

    public enum MicState: String, Sendable, Equatable, CaseIterable {
        case listening, finishing
        case maxDuration = "max_duration"
        case finished, cancelled, stopped
        case timedOut = "timed_out"
        case speechFailed = "speech_failed"
        case audioFailed = "audio_failed"
        case refused

        /// `listening`, `finishing` and `maxDuration` are not terminal: a final transcript still follows.
        public var isTerminal: Bool {
            switch self {
            case .listening, .finishing, .maxDuration: false
            default: true
            }
        }
    }

    public enum MicReason: String, Sendable, Equatable, CaseIterable {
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
        case sttNotOnDevice = "stt_not_on_device"
        case routingUnavailable = "routing_unavailable"
        case noClientVoice = "no_client_voice"
    }

    /// ADR 0083 (app channel 1.14): the client's microphone echo mode on `listening`: `cancelled` (voice
    /// processing takes the Mac's own sound out of the input) or `raw`.
    public enum MicEcho: String, Sendable, Equatable, CaseIterable {
        case cancelled, raw
    }

    /// ADR 0088 (app channel 1.16): where this utterance's speech is recognised, on `listening`: `cloud`
    /// (its audio also goes to the cloud provider, Deepgram) or `on_device`. Absent or null: on this Mac.
    public enum MicSpeech: String, Sendable, Equatable, CaseIterable {
        case onDevice = "on_device"
        case cloud
    }

    public struct Mic: Sendable, Equatable {
        public let id: String
        public let state: MicState
        public let reason: MicReason?
        /// Only on `listening` (nil otherwise, or from a brain that doesn't say: the raw mic's rules).
        public let echo: MicEcho?
        /// ADR 0088: only on `listening`; nil means on this Mac.
        public let speech: MicSpeech?

        public init(
            id: String, state: MicState, reason: MicReason?, echo: MicEcho? = nil, speech: MicSpeech? = nil
        ) {
            self.id = id
            self.state = state
            self.reason = reason
            self.echo = echo
            self.speech = speech
        }
    }

    public struct Heard: Sendable, Equatable {
        public let id: String
        public let final: Bool
        public let text: String

        public init(id: String, final: Bool, text: String) {
            self.id = id
            self.final = final
            self.text = text
        }
    }

    /// `utt_` + 16…32 ASCII letters or digits (the app mints 20; a valid v1 `utterance_id` too).
    public static func isUtteranceID(_ id: String) -> Bool {
        let bytes = Array(id.utf8)
        guard bytes.count >= 20, bytes.count <= 36, id.hasPrefix("utt_") else { return false }
        return bytes.dropFirst(4).allSatisfy {
            (0x30...0x39).contains($0) || (0x41...0x5A).contains($0) || (0x61...0x7A).contains($0)
        }
    }

    static func utteranceID(_ fields: JSONObject, _ what: String) throws(Invalid) -> String {
        guard case .string(let id) = fields["id"], isUtteranceID(id) else {
            throw Invalid(what: "\(what).id")
        }
        return id
    }

    static func mic(_ body: JSONValue) throws(Invalid) -> Mic {
        var keys: Set<String> = ["id", "reason", "state"]
        if case .object(let raw) = body {
            let present = Set(raw.members.map(\.key))
            keys.formUnion(present.intersection(["echo", "speech"]))  // optional (1.14, 1.16)
        }
        let fields = try object(body, keys: keys, "mic")
        let id = try utteranceID(fields, "mic")
        guard case .string(let rawState) = fields["state"], let state = MicState(rawValue: rawState) else {
            throw Invalid(what: "mic.state")
        }
        var reason: MicReason?
        switch fields["reason"] {
        case .null?: reason = nil
        case .string(let raw)?:
            guard let known = MicReason(rawValue: raw) else { throw Invalid(what: "mic.reason") }
            reason = known
        default: throw Invalid(what: "mic.reason")
        }
        guard (state == .refused) == (reason != nil) else { throw Invalid(what: "mic.reason") }
        var echo: MicEcho?
        switch fields["echo"] {
        case nil, .null?: echo = nil
        case .string(let raw)? where state == .listening:
            guard let known = MicEcho(rawValue: raw) else { throw Invalid(what: "mic.echo") }
            echo = known
        default: throw Invalid(what: "mic.echo")
        }
        var speech: MicSpeech?
        switch fields["speech"] {
        case nil, .null?: speech = nil
        case .string(let raw)? where state == .listening:
            guard let known = MicSpeech(rawValue: raw) else { throw Invalid(what: "mic.speech") }
            speech = known
        default: throw Invalid(what: "mic.speech")
        }
        return Mic(id: id, state: state, reason: reason, echo: echo, speech: speech)
    }

    static func heard(_ body: JSONValue) throws(Invalid) -> Heard {
        let fields = try object(body, keys: ["final", "id", "text"], "heard")
        let id = try utteranceID(fields, "heard")
        guard case .bool(let final) = fields["final"] else { throw Invalid(what: "heard.final") }
        guard case .string(let text) = fields["text"], text.unicodeScalars.count <= heardMax else {
            throw Invalid(what: "heard.text")
        }
        return Heard(id: id, final: final, text: text)
    }

    /// The encoder refuses what the brain's decoder would refuse (`app` on `start` only, a bundle id).
    static func checkListen(id: String, op: ListenOp, app: String?) throws(Invalid) {
        guard isUtteranceID(id) else { throw Invalid(what: "listen.id") }
        switch (op, app) {
        case (.start, let app?):
            guard (1...255).contains(app.utf8.count), app.utf8.allSatisfy({ isBundleByte($0) }) else {
                throw Invalid(what: "listen.app")
            }
        case (.start, nil): throw Invalid(what: "listen.app")
        case (_, nil): break
        case (_, .some): throw Invalid(what: "listen.app")
        }
    }
}
