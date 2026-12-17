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

/// A payload with no samples: pure code only ever counts frames.
public struct FakePayload: AudioPayload {
    public let tag: Int

    public init(tag: Int = 0) {
        self.tag = tag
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
