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
    /// F094: how long an early `finalize` takes, what it yields, and whether it throws.
    public var finalizeTakes: Duration = .zero
    public var finalizeResults: [SpeechResult] = []
    public var finalizeError: SpeechBackendError?
    /// Every `finalize` waits until the test calls `resolveFinalizes` (one that never completes).
    public var finalizeHangs = false
    public private(set) var engines: [SpeechEngine] = []
    private var given: [[String]] = []
    /// The hint words each `startSession(engine:hints:)` was given, in order.
    public var hintsGiven: [[String]] { lock.withLock { given } }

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

    public func startSession(
        engine: SpeechEngine, hints: @escaping @Sendable () -> [String]
    ) async throws(SpeechBackendError) -> any SpeechSession {
        let words = hints()
        lock.withLock { given.append(words) }
        return try await startSession(engine: engine)
    }

    public func startSession(engine: SpeechEngine) async throws(SpeechBackendError) -> any SpeechSession {
        log.record("startSession")
        lock.withLock { engines.append(engine) }
        if startTakes > .zero { try? await clock.sleep(for: startTakes) }
        if let startError { throw startError }
        let session = FakeSpeechSession(
            log: log, clock: clock, format: format, finishTakes: finishTakes, finishResults: finishResults,
            finalize: FakeFinalize(
                takes: finalizeTakes, results: finalizeResults, error: finalizeError, hangs: finalizeHangs))
        lock.withLock { made.append(session) }
        return session
    }
}

/// How a fake session's early finalize behaves.
struct FakeFinalize: Sendable {
    var takes: Duration
    var results: [SpeechResult]
    var error: SpeechBackendError?
    var hangs: Bool
}

/// One `finalize(throughUs:)` call: where it asked to finalize, how much audio had been fed by then, and the
/// clock reading.
public struct FinalizeCall: Sendable, Equatable {
    public let throughUs: Int64
    public let fedUs: Int64
    public let at: Duration
}

public final class FakeSpeechSession: SpeechSession, @unchecked Sendable {
    private let lock = NSLock()
    private let log: CallLog
    private let clock: ManualAudioClock
    private let continuation: AsyncThrowingStream<SpeechResult, any Error>.Continuation
    private let finishTakes: Duration
    private let finishResults: [SpeechResult]
    private var chunks: [AudioChunk] = []
    private let finalizing: FakeFinalize
    private var calls: [FinalizeCall] = []
    private var pending: [CheckedContinuation<SpeechBackendError?, Never>] = []

    public let format: AudioFormatSpec
    public let results: AsyncThrowingStream<SpeechResult, any Error>

    init(
        log: CallLog, clock: ManualAudioClock, format: AudioFormatSpec, finishTakes: Duration,
        finishResults: [SpeechResult], finalize: FakeFinalize
    ) {
        self.log = log
        self.clock = clock
        self.format = format
        self.finishTakes = finishTakes
        self.finishResults = finishResults
        finalizing = finalize
        (results, continuation) = AsyncThrowingStream.makeStream(of: SpeechResult.self)
    }

    /// Frames fed, in order.
    public var fed: [AudioChunk] { lock.withLock { chunks } }
    public var fedFrames: Int { fed.reduce(0) { $0 + $1.frameCount } }

    public func feed(_ chunk: AudioChunk) {
        lock.withLock { chunks.append(chunk) }
    }

    public var finalizeCalls: [FinalizeCall] { lock.withLock { calls } }
    /// Finalize calls waiting for `resolveFinalizes`.
    public var pendingFinalizes: Int { lock.withLock { pending.count } }

    public func finalize(throughUs: Int64) async throws(SpeechBackendError) {
        log.record("finalize")
        let at = clock.now.offset
        lock.withLock {
            let fedUs = chunks.reduce(Int64(0)) {
                $0 + Int64($1.frameCount) * 1_000_000 / Int64(max($1.sampleRate, 1))
            }
            calls.append(FinalizeCall(throughUs: throughUs, fedUs: fedUs, at: at))
        }
        if finalizing.hangs {
            let error: SpeechBackendError? = await withCheckedContinuation { wait in
                lock.withLock { pending.append(wait) }
            }
            if let error { throw error }
        }
        if finalizing.takes > .zero { try? await clock.sleep(for: finalizing.takes) }
        if let error = finalizing.error { throw error }
        for result in finalizing.results { continuation.yield(result) }
    }

    /// Lets every hung finalize return (nil) or throw.
    public func resolveFinalizes(throwing error: SpeechBackendError?) {
        let waiting = lock.withLock {
            let all = pending
            pending.removeAll()
            return all
        }
        for wait in waiting { wait.resume(returning: error) }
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

    private var hintUpdates: [[String]] = []
    /// Every mid-utterance `setHints`, in order.
    public var hintsSet: [[String]] { lock.withLock { hintUpdates } }

    public func setHints(_ words: [String]) async {
        lock.withLock { hintUpdates.append(words) }
    }

    /// Test controls over the results stream.
    public func yield(_ result: SpeechResult) { continuation.yield(result) }
    public func endStream() { continuation.finish() }
    public func failStream(_ error: SpeechBackendError) { continuation.finish(throwing: error) }
}
