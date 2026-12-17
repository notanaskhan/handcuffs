import Foundation
import HCAudio

/// A scripted recognizer. Records `probe` and `startSession` in the shared log; each session records
/// `finish` and `cancel`. Delays run on the manual clock, so a test controls every await.
public final class FakeSpeechBackend: SpeechBackend, @unchecked Sendable {
    private let lock = NSLock()
    private let log: CallLog
    private let clock: ManualAudioClock
    private var made: [FakeSpeechSession] = []

    public var probeResult = SpeechProbe(
        transcriberAvailable: true, transcriberLocale: Locale(identifier: "en_US"),
        transcriberAssets: .installed,
        dictationLocale: Locale(identifier: "en_US"), dictationAssets: .installed)
    public var probeTakes: Duration = .zero
    public var startTakes: Duration = .zero
    public var startError: SpeechBackendError?
    public var format = AudioFormatSpec(sampleRate: 16_000, channels: 1, sample: .int16)
    /// How long a session's `finish()` takes before it ends the results stream.
    public var finishTakes: Duration = .zero
    /// Results a session yields during `finish()`, before ending its stream.
    public var finishResults: [SpeechResult] = []
    public private(set) var engines: [SpeechEngine] = []

    public init(log: CallLog, clock: ManualAudioClock) {
        self.log = log
        self.clock = clock
    }

    public var sessions: [FakeSpeechSession] { lock.withLock { made } }
    public var session: FakeSpeechSession? { sessions.last }

    public func probe(locale: Locale) async -> SpeechProbe {
        log.record("probe")
        if probeTakes > .zero { try? await clock.sleep(for: probeTakes) }
        return probeResult
    }

    public func startSession(engine: SpeechEngine) async throws(SpeechBackendError) -> any SpeechSession {
        log.record("startSession")
        lock.withLock { engines.append(engine) }
        if startTakes > .zero { try? await clock.sleep(for: startTakes) }
        if let startError { throw startError }
        let session = FakeSpeechSession(
            log: log, clock: clock, format: format, finishTakes: finishTakes, finishResults: finishResults)
        lock.withLock { made.append(session) }
        return session
    }
}

public final class FakeSpeechSession: SpeechSession, @unchecked Sendable {
    private let lock = NSLock()
    private let log: CallLog
    private let clock: ManualAudioClock
    private let continuation: AsyncThrowingStream<SpeechResult, any Error>.Continuation
    private let finishTakes: Duration
    private let finishResults: [SpeechResult]
    private var chunks: [AudioChunk] = []

    public let format: AudioFormatSpec
    public let results: AsyncThrowingStream<SpeechResult, any Error>

    init(
        log: CallLog, clock: ManualAudioClock, format: AudioFormatSpec, finishTakes: Duration,
        finishResults: [SpeechResult]
    ) {
        self.log = log
        self.clock = clock
        self.format = format
        self.finishTakes = finishTakes
        self.finishResults = finishResults
        (results, continuation) = AsyncThrowingStream.makeStream(of: SpeechResult.self)
    }

    /// Frames fed, in order.
    public var fed: [AudioChunk] { lock.withLock { chunks } }
    public var fedFrames: Int { fed.reduce(0) { $0 + $1.frameCount } }

    public func feed(_ chunk: AudioChunk) {
        lock.withLock { chunks.append(chunk) }
    }

    public func finish() async throws(SpeechBackendError) {
        log.record("finish")
        if finishTakes > .zero { try? await clock.sleep(for: finishTakes) }
        for result in finishResults { continuation.yield(result) }
        continuation.finish()
    }

    public func cancel() async {
        log.record("cancel")
        continuation.finish()
    }

    /// Test controls over the results stream.
    public func yield(_ result: SpeechResult) { continuation.yield(result) }
    public func endStream() { continuation.finish() }
    public func failStream(_ error: SpeechBackendError) { continuation.finish(throwing: error) }
}
