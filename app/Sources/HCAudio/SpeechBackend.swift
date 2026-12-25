import Foundation

/// Model asset state per engine, copied as a fact from the system's asset inventory.
public enum AssetState: String, Sendable, Equatable {
    case installed, supported, downloading, unsupported
}

/// Facts from the recognizer, no decisions: device support, locale matches and asset status per engine.
public struct SpeechProbe: Sendable, Equatable {
    public var transcriberAvailable: Bool
    public var transcriberLocale: Locale?
    public var transcriberAssets: AssetState
    public var dictationLocale: Locale?
    public var dictationAssets: AssetState
    /// Where the transcriber's locale came from (`SpeechLocale`); nil when none matched or not reported.
    public var transcriberLocaleSource: SpeechLocale.Source?

    public init(
        transcriberAvailable: Bool, transcriberLocale: Locale?, transcriberAssets: AssetState,
        dictationLocale: Locale?, dictationAssets: AssetState,
        transcriberLocaleSource: SpeechLocale.Source? = nil
    ) {
        self.transcriberAvailable = transcriberAvailable
        self.transcriberLocale = transcriberLocale
        self.transcriberAssets = transcriberAssets
        self.dictationLocale = dictationLocale
        self.dictationAssets = dictationAssets
        self.transcriberLocaleSource = transcriberLocaleSource
    }
}

/// The on-device engine for one session. Exactly two kinds, both on-device analyzer modules (ADR 0016).
public struct SpeechEngine: Sendable, Equatable {
    public enum Kind: String, Sendable, Equatable, CaseIterable {
        case transcriber, dictation
    }

    public var kind: Kind
    public var locale: Locale

    public init(kind: Kind, locale: Locale) {
        self.kind = kind
        self.locale = locale
    }
}

/// One recognizer result, times as raw media times from the utterance's first sample.
public struct SpeechResult: Sendable, Equatable {
    public var rangeStart: RawTime
    public var rangeEnd: RawTime
    public var finalizedThrough: RawTime
    public var text: String
    /// Per-run confidence in 0...1, as reported.
    public var confidences: [Double]

    public init(
        rangeStart: RawTime, rangeEnd: RawTime, finalizedThrough: RawTime, text: String, confidences: [Double]
    ) {
        self.rangeStart = rangeStart
        self.rangeEnd = rangeEnd
        self.finalizedThrough = finalizedThrough
        self.text = text
        self.confidences = confidences
    }
}

/// Codes only, never a message string.
public enum SpeechBackendError: Error, Equatable, Sendable {
    case noAudioFormat
    case failed(code: Int)

    public var code: Int {
        switch self {
        case .noAudioFormat: 10
        case .failed(let code): code
        }
    }
}

/// One analysis session for one utterance.
public protocol SpeechSession: Sendable {
    /// The analyzer's preferred mono format; the microphone is converted to it.
    var format: AudioFormatSpec { get }
    var results: AsyncThrowingStream<SpeechResult, any Error> { get }
    /// Non-blocking hand-off of one chunk.
    func feed(_ chunk: AudioChunk)
    /// Finalize what was heard up to `throughUs` (µs from the utterance start) without ending the session
    /// (F094's early finalize, during a pause). Its results arrive through `results`; it sends nothing.
    func finalize(throughUs: Int64) async throws(SpeechBackendError)
    /// End of input: finalize everything, then the results stream ends.
    func finish() async throws(SpeechBackendError)
    /// Drop everything; the results stream ends with nothing more.
    func cancel() async
    /// Replace the recognizer's hint words (`SpeechHints`) mid-utterance, e.g. after the front app changed.
    func setHints(_ words: [String]) async
}

extension SpeechSession {
    public func setHints(_ words: [String]) async {}
}

/// The recognizer seam (plan § 2.2). The real backend is on-device only; tests use a fake.
public protocol SpeechBackend: Sendable {
    /// Facts only. No downloads, no prompts.
    func probe(locale: Locale) async -> SpeechProbe
    func startSession(engine: SpeechEngine) async throws(SpeechBackendError) -> any SpeechSession
    /// The same, with hint words (`SpeechHints`) given to the analyzer before any audio. `hints` may take a
    /// moment (it reads the front app): the real backend reads it while the model is prepared.
    func startSession(
        engine: SpeechEngine, hints: @escaping @Sendable () -> [String]
    ) async throws(SpeechBackendError) -> any SpeechSession
}

extension SpeechBackend {
    public func startSession(
        engine: SpeechEngine, hints: @escaping @Sendable () -> [String]
    ) async throws(SpeechBackendError) -> any SpeechSession {
        try await startSession(engine: engine)
    }
}
