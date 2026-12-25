import Foundation
import HCAudio

/// A scripted microphone. Records `permission`, `start` and `stop` in the shared log; tests deliver
/// chunks with `deliver(ms:)`. Never touches a device or TCC.
public final class FakeAudioBackend: AudioBackend, @unchecked Sendable {
    private let lock = NSLock()
    private let log: CallLog
    private var chunkSink: (@Sendable (AudioChunk) -> Void)?
    private var interruptSink: (@Sendable (AudioBackendError) -> Void)?
    private var running = false
    private var nextFrame: Int64 = 0
    private var formats: [AudioFormatSpec] = []
    private var allSinks: [@Sendable (AudioChunk) -> Void] = []
    private var stoppedOn: [String?] = []

    public var permission: MicPermission = .granted
    public var startError: AudioBackendError?
    /// Breaks the backend contract on purpose: chunks are still delivered after `stop()`.
    public var lateChunks = false
    /// Fires `onInterrupt` with this error from inside `start`, after the mic is running (a device change
    /// during start-up).
    public var interruptDuringStart: AudioBackendError?
    /// Runs inside `start`, after the mic is running (e.g. a test sets the stop latch there).
    public var duringStart: (@Sendable () -> Void)?

    /// ADR 0083: the echo mode a running capture reports (nil: a backend without echo cancellation).
    public var echo: EchoMode?
    private var echoObserver: (@Sendable (EchoMode) -> Void)?

    public var echoMode: EchoMode? { lock.withLock { running ? echo : nil } }

    public func observeEcho(_ onChange: @escaping @Sendable (EchoMode) -> Void) {
        lock.withLock { echoObserver = onChange }
    }

    /// ADR 0083: voice processing gave only silence: the raw microphone takes over, the observer is told.
    public func fallBackToRaw() {
        let observer: (@Sendable (EchoMode) -> Void)? = lock.withLock {
            echo = .raw
            return running ? echoObserver : nil
        }
        observer?(.raw)
    }

    public init(log: CallLog) {
        self.log = log
    }

    public var isRunning: Bool { lock.withLock { running } }
    public var startedFormats: [AudioFormatSpec] { lock.withLock { formats } }

    public func microphonePermission() -> MicPermission {
        log.record("permission")
        return permission
    }

    public func start(
        format: AudioFormatSpec, onChunk: @escaping @Sendable (AudioChunk) -> Void,
        onInterrupt: @escaping @Sendable (AudioBackendError) -> Void
    ) throws(AudioBackendError) {
        log.record("start")
        if let startError { throw startError }
        lock.withLock {
            chunkSink = onChunk
            allSinks.append(onChunk)
            interruptSink = onInterrupt
            running = true
            nextFrame = 0
            formats.append(format)
        }
        duringStart?()
        if let interruptDuringStart { onInterrupt(interruptDuringStart) }
    }

    /// For each `stop()`, the `ListenQueue` label if it ran on that queue, else nil (the caller's thread).
    public var stopQueues: [String?] { lock.withLock { stoppedOn } }

    public func stop() {
        log.record("stop")
        let queue = DispatchQueue.getSpecific(key: ListenQueue.key)
        lock.withLock {
            stoppedOn.append(queue)
            running = false
            if !lateChunks {
                chunkSink = nil
                interruptSink = nil
            }
        }
    }

    /// Delivers `ms` milliseconds of audio at `sampleRate` as one chunk (if running, or in late mode), with
    /// `level` dBFS (nil = unknown, as F093's tests deliver).
    @discardableResult
    public func deliver(ms: Int, sampleRate: Int = 16_000, level: Int? = nil, tag: Int = 0) -> Bool {
        let (sink, chunk): ((@Sendable (AudioChunk) -> Void)?, AudioChunk) = lock.withLock {
            let frames = sampleRate * ms / 1000
            let chunk = AudioChunk(
                startFrame: nextFrame, frameCount: frames, sampleRate: sampleRate,
                payload: FakePayload(tag: tag, frames: frames), level: level)
            nextFrame += Int64(frames)
            return (running || lateChunks ? chunkSink : nil, chunk)
        }
        guard let sink else { return false }
        sink(chunk)
        return true
    }

    /// Delivers one chunk through the sink handed to the `index`-th `start` (a stale tap from an earlier
    /// utterance).
    public func deliver(viaStart index: Int, ms: Int, sampleRate: Int = 16_000) {
        let sink = lock.withLock { allSinks.indices.contains(index) ? allSinks[index] : nil }
        let frames = sampleRate * ms / 1000
        sink?(AudioChunk(startFrame: 0, frameCount: frames, sampleRate: sampleRate, payload: FakePayload()))
    }

    public func interrupt(_ error: AudioBackendError) {
        let sink = lock.withLock { interruptSink }
        sink?(error)
    }
}
