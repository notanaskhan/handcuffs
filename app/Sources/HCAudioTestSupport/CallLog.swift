import Foundation
import HCAudio

/// One ordered call log shared by the fake audio and speech backends, so a test can assert the exact
/// sequence across both (`[permission, probe, startSession, cancel]`).
public final class CallLog: @unchecked Sendable {
    private let lock = NSLock()
    private var entries: [String] = []

    public init() {}

    public var calls: [String] { lock.withLock { entries } }

    public func record(_ call: String) {
        lock.withLock { entries.append(call) }
    }
}

/// A payload with no real samples: pure code only ever counts frames. ADR 0088: as PCM16 it is `frames`
/// samples of `tag` (the cloud tap's tests count and tell chunks apart by it).
public struct FakePayload: AudioPayload, PCM16Convertible {
    public let tag: Int
    public let frames: Int

    public init(tag: Int = 0, frames: Int = 0) {
        self.tag = tag
        self.frames = frames
    }

    public func pcm16Mono(sampleRate target: Int) -> [Int16] {
        Array(repeating: Int16(truncatingIfNeeded: tag), count: frames)
    }
}

extension SpeechResult {
    /// A result with times in milliseconds from the utterance start. `finalizedThroughMs` nil means the
    /// result is volatile with finalization at 0.
    public static func fake(
        _ text: String, startMs: Int64, endMs: Int64, finalizedThroughMs: Int64? = nil,
        confidences: [Double] = []
    ) -> SpeechResult {
        SpeechResult(
            rangeStart: RawTime(micros: startMs * 1000), rangeEnd: RawTime(micros: endMs * 1000),
            finalizedThrough: RawTime(micros: (finalizedThroughMs ?? 0) * 1000), text: text,
            confidences: confidences)
    }
}
