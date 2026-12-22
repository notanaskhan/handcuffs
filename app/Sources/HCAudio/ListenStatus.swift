import Foundation

/// Private mode as HCAudio sees it, mirroring the client's PrivateLatch state (HCClient maps it).
/// Private mode limits which app is read; the user's own voice is on-device in every mode, so only an
/// invalid latch refuses listening (fail closed).
public enum ListenPrivacy: Sendable, Equatable {
    case off
    case app(String)
    case invalid
}

/// Why `begin` didn't start listening. No associated text, ever.
public enum ListenRefusal: Sendable, Equatable {
    case stopped
    case privateModeInvalid
    case busy
    case microphoneDenied
    case microphoneNotDetermined
    case sttUnavailable(SttUnavailable)
    case speechFailed(code: Int)
    case audioFailed(code: Int)
    /// F102: `begin(id:)` was given something that isn't an utterance id. Never on the wire.
    case badID

    /// Fixed user-facing text (F102's indicator shows it).
    public var message: String {
        switch self {
        case .stopped: "Stopped. Start a new session to talk again."
        case .privateModeInvalid: "Private mode isn't set up correctly, so voice input is off."
        case .busy: "Already listening."
        case .microphoneDenied:
            "Microphone access is off for handcuffs. Turn it on in System Settings › Privacy & Security › Microphone."
        case .microphoneNotDetermined: "Voice input needs Microphone access. handcuffs will ask during setup."
        case .sttUnavailable(.assetsNotInstalled):
            "On-device speech recognition isn't installed for this language yet."
        case .sttUnavailable(.assetsDownloading): "On-device speech recognition is still downloading."
        case .sttUnavailable(.localeUnsupported):
            "On-device speech recognition doesn't support this language."
        case .sttUnavailable(.deviceUnsupported): "This Mac doesn't support on-device speech recognition."
        case .speechFailed: "Speech recognition failed to start."
        case .audioFailed: "The microphone couldn't start."
        case .badID: "Voice input got a malformed request."
        }
    }
}

/// What the controller reports as an utterance moves along. No text from the user, ever.
public enum ListenStatus: Sendable, Equatable {
    case listening
    case finishing
    /// The one final transcript was sent (or offered to `send`).
    case finished
    case cancelled
    case stopped
    case timedOut
    /// The cap (`ListenConfig.maxAudio`) was reached; the utterance ends as if push-to-talk were released.
    case maxDuration
    /// A trailing pause while push-to-talk is held committed the utterance, as if it were released (F094).
    case endpointed
    case speechFailed(code: Int)
    case audioFailed(code: Int)
    case refused(ListenRefusal)

    /// `speechFailed` code: the results stream ended on its own while still listening (Rev 2 item 2).
    public static let endedEarly = -1
    /// `speechFailed` code: a media time overflowed microseconds (Rev 2 item 3).
    public static let timeOverflow = -2
    /// `speechFailed` code: the results stream threw something that isn't a backend error.
    public static let unknownError = -3
}

public enum ListenOutcome: String, Sendable, Equatable {
    case finalSent = "final_sent"
    case cancelled, stopped
    case timedOut = "timed_out"
    case speechFailed = "speech_failed"
    case audioFailed = "audio_failed"
}

/// Numbers only (plus the generated utterance id): never transcript text.
public struct ListenSpan: Sendable, Equatable {
    public var utteranceId: String
    /// begin → microphone running.
    public var startUs: Int64?
    /// begin → first partial sent.
    public var firstPartialUs: Int64?
    /// end (release, endpoint or cap) → final sent.
    public var tailUs: Int64?
    /// Audio fed to the recognizer.
    public var audioUs: Int64
    public var partialsSent: Int
    public var partialsDropped: Int
    public var sendFailures: Int
    public var resultsIgnored: Int
    public var outcome: ListenOutcome
    /// Audio time (µs from the first sample) at the end of the last chunk counted as speech (F094).
    public var speechEndUs: Int64?
    /// `stt_tail`: the last speech chunk's arrival → final sent, on the injected clock. nil without a final
    /// or when that chunk's level was unknown. Understates by up to one chunk plus input latency.
    public var sttTailUs: Int64?
    /// Audio counted as speech.
    public var speechUs: Int64
    public var earlyFinalizations: Int
    public var earlyFinalizeFailures: Int
    /// A trailing pause committed the utterance (not the release or the cap).
    public var endpointed: Bool

    public init(
        utteranceId: String, startUs: Int64?, firstPartialUs: Int64?, tailUs: Int64?, audioUs: Int64,
        partialsSent: Int, partialsDropped: Int, sendFailures: Int, resultsIgnored: Int,
        outcome: ListenOutcome, speechEndUs: Int64? = nil, sttTailUs: Int64? = nil, speechUs: Int64 = 0,
        earlyFinalizations: Int = 0, earlyFinalizeFailures: Int = 0, endpointed: Bool = false
    ) {
        self.speechEndUs = speechEndUs
        self.sttTailUs = sttTailUs
        self.speechUs = speechUs
        self.earlyFinalizations = earlyFinalizations
        self.earlyFinalizeFailures = earlyFinalizeFailures
        self.endpointed = endpointed
        self.utteranceId = utteranceId
        self.startUs = startUs
        self.firstPartialUs = firstPartialUs
        self.tailUs = tailUs
        self.audioUs = audioUs
        self.partialsSent = partialsSent
        self.partialsDropped = partialsDropped
        self.sendFailures = sendFailures
        self.resultsIgnored = resultsIgnored
        self.outcome = outcome
    }
}

/// Tunables; tests may override every field.
public struct ListenConfig: Sendable {
    public var locale: Locale
    public var partialInterval: Duration
    public var finalizeTimeout: Duration
    public var maxAudio: Duration
    public var backstop: Duration
    /// Trailing-pause thresholds (F094); validated when the controller is built.
    public var endpointing: EndpointConfig

    public static let standard = ListenConfig(
        locale: .current, partialInterval: .milliseconds(100), finalizeTimeout: .milliseconds(1500),
        maxAudio: .seconds(30), backstop: .seconds(32), endpointing: .standard)

    /// The app's voice key (tap to start, ADR 0068): `standard` with the `EndpointConfig.tapToStart` endpoint.
    public static let tapToStart: ListenConfig = {
        var config = ListenConfig.standard
        config.endpointing = .tapToStart
        return config
    }()

    /// The app's voice key, hands-free (ADR 0068 amendments 2026-12-22 and 2026-12-23): each command ends on a
    /// smart pause (`EndpointConfig.handsFree`), a 2-minute cap per utterance (backstop 2 s later),
    /// and a 3 s finalize timeout (a timeout drops the utterance, so a long dictation gets more room). Apple's
    /// one-minute audio limit is documented for SFSpeechRecognizer (a network service), not for SpeechAnalyzer /
    /// SpeechTranscriber / DictationTranscriber, whose pages state no duration limit (checked 2026-12-22); the
    /// 2 minutes are ours, sized so ~2000 scalars (the task limit) rarely overflow.
    public static let voiceKey: ListenConfig = {
        var config = ListenConfig.standard
        config.endpointing = .voiceKey
        config.maxAudio = .seconds(120)
        config.backstop = .seconds(122)
        config.finalizeTimeout = .seconds(3)
        return config
    }()

    public init(
        locale: Locale, partialInterval: Duration, finalizeTimeout: Duration, maxAudio: Duration,
        backstop: Duration, endpointing: EndpointConfig = .standard
    ) {
        self.endpointing = endpointing
        self.locale = locale
        self.partialInterval = partialInterval
        self.finalizeTimeout = finalizeTimeout
        self.maxAudio = maxAudio
        self.backstop = backstop
    }
}

/// `utt_` + 12 hex digits from one random draw per process + `_` + a counter.
public final class UtteranceIDs: @unchecked Sendable {
    private let lock = NSLock()
    private let prefix: String
    private var count = 0

    public init(random: () -> UInt64 = { UInt64.random(in: 0...UInt64.max) }) {
        let hex = String(random() & 0xFFFF_FFFF_FFFF, radix: 16)
        prefix = String(repeating: "0", count: 12 - hex.count) + hex
    }

    public func next() -> String {
        lock.withLock {
            count += 1
            return "utt_\(prefix)_\(count)"
        }
    }
}
