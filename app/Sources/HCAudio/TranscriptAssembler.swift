import Foundation

/// Results → one utterance's text, from the recognizer's documented semantics:
/// - a result is final when the finalized-through time reaches its range end;
/// - a volatile result replaces earlier volatile text from its range start on;
/// - a volatile segment becomes final once a later result's finalization time passes its end, even if it is
///   never reissued as final;
/// - an empty volatile text revokes the volatile text from its start on;
/// - nothing may arrive for audio before the finalized point (such a result is ignored and counted).
/// Times go through `AudioTime`: a non-numeric finalization time changes nothing, a non-numeric range is
/// ignored, and only an overflow is a failure.
public struct TranscriptAssembler: Sendable {
    public enum Outcome: Sendable, Equatable {
        case updated, ignored, overflow
    }

    private struct Segment: Sendable {
        var startUs: Int64
        var endUs: Int64
        var text: String
        var confidences: [Double]
    }

    private var finalized: [Segment] = []
    private var volatile: [Segment] = []
    public private(set) var finalizedThroughUs: Int64 = 0
    public private(set) var audioEndUs: Int64 = 0
    public private(set) var ignored = 0

    public init() {}

    public mutating func apply(_ result: SpeechResult) -> Outcome {
        let start = AudioTime.micros(result.rangeStart)
        let end = AudioTime.micros(result.rangeEnd)
        let through = AudioTime.micros(result.finalizedThrough)
        if [start, end, through].contains(.overflow) { return .overflow }
        guard case .micros(let startUs) = start, case .micros(let endUs) = end, endUs >= startUs,
            startUs >= finalizedThroughUs
        else {
            ignored += 1
            return .ignored
        }
        if case .micros(let throughUs) = through { finalizedThroughUs = max(finalizedThroughUs, throughUs) }
        volatile.removeAll { $0.endUs > startUs }
        let segment = Segment(
            startUs: startUs, endUs: endUs, text: result.text, confidences: result.confidences)
        if !result.text.isEmpty {
            if endUs <= finalizedThroughUs { finalized.append(segment) } else { volatile.append(segment) }
        }
        let settled = volatile.filter { $0.endUs <= finalizedThroughUs }
        finalized += settled
        volatile.removeAll { $0.endUs <= finalizedThroughUs }
        audioEndUs = max(audioEndUs, endUs)
        return .updated
    }

    /// End of input: the recognizer finalized everything, so the remaining volatile text is final.
    public mutating func finishAll() {
        finalized += volatile
        volatile.removeAll()
    }

    /// Finalized then volatile segments in audio order, as given (the recognizer's text carries its spacing).
    public var text: String {
        (finalized + volatile).sorted { $0.startUs < $1.startUs }.map(\.text).joined()
    }

    /// Any words heard yet (empty texts are never stored, so this is cheaper than `text`).
    public var hasText: Bool { !finalized.isEmpty || !volatile.isEmpty }

    public var confidencePct: Int? {
        Confidence.pct((finalized + volatile).flatMap(\.confidences))
    }
}
