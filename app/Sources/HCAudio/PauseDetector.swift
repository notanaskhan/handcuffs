import Foundation

/// Endpointing thresholds (F094 contract Decision 2, Rev 2). Every field may be overridden; `validated()`
/// clamps what makes no sense.
public struct EndpointConfig: Sendable, Equatable {
    /// A chunk is speech when its level is at least the noise floor plus this.
    public var marginDb: Int
    public var initialFloorDb: Int
    /// How fast quiet chunks above the floor may raise it, per second of audio.
    public var floorRiseDbPerSecond: Double
    public var floorRange: ClosedRange<Int>
    /// At or below this a chunk is digital silence: silence, but it never moves the floor.
    public var digitalSilenceDb: Int
    /// Speech audio needed before trailing silence counts.
    public var minSpeech: Duration
    /// Trailing silence that starts an early finalize.
    public var finalizeAfter: Duration
    /// Trailing silence that commits the utterance while push-to-talk is held; nil is release-only.
    public var endpointAfter: Duration?
    /// Hands-free (ADR 0068, 2026-12-23 amendment): the longer trailing silence used instead of `endpointAfter`
    /// while the words so far sound unfinished (`UnfinishedSpeech`). Nil: no extension.
    public var unfinishedEndpointAfter: Duration? = nil

    public static let standard = EndpointConfig(
        marginDb: 10, initialFloorDb: -60, floorRiseDbPerSecond: 1, floorRange: -90 ... -40,
        digitalSilenceDb: -100, minSpeech: .milliseconds(100), finalizeAfter: .milliseconds(300),
        endpointAfter: .milliseconds(500))

    /// Tap to start (ADR 0068): nothing is held, so the endpoint is how most utterances end. 600 ms (speed,
    /// ADR 0069; was 800) still leaves room for a breath between words (fluent pauses are well under 300 ms) and
    /// is 200 ms sooner on every voice task; the early finalize still starts at 300 ms, so the final is usually
    /// ready when the endpoint commits. Change `tapToStartEndpoint` to tune it.
    public static let tapToStartEndpoint: Duration = .milliseconds(600)

    public static let tapToStart: EndpointConfig = {
        var config = EndpointConfig.standard
        config.endpointAfter = tapToStartEndpoint
        return config
    }()

    /// Continuous (ADR 0068 amendment, 2026-12-22): no endpoint, so a pause never ends the utterance; only a
    /// press, Esc or the cap do. Superseded for the voice key by `handsFree`; kept for the manual check tool.
    public static let continuous: EndpointConfig = {
        var config = EndpointConfig.standard
        config.endpointAfter = nil
        return config
    }()

    /// Hands-free listening (ADR 0068 amendment 2026-12-23, human: "i just want it to be able to do it just by
    /// voice"): each spoken command ends on a smart pause. `handsFreeEndpoint` of quiet after speech commits it;
    /// while the words so far sound unfinished ("and", "then", "to", a trailing comma…) it waits
    /// `handsFreeUnfinishedEndpoint` instead. The early finalize at 300 ms stays, so the final is usually ready
    /// when the endpoint commits. Tune here.
    public static let handsFreeEndpoint: Duration = .milliseconds(1200)
    public static let handsFreeUnfinishedEndpoint: Duration = .milliseconds(2200)

    public static let handsFree: EndpointConfig = {
        var config = EndpointConfig.standard
        config.endpointAfter = handsFreeEndpoint
        config.unfinishedEndpointAfter = handsFreeUnfinishedEndpoint
        return config
    }()

    /// The app's voice key: hands-free.
    public static let voiceKey: EndpointConfig = handsFree

    public init(
        marginDb: Int, initialFloorDb: Int, floorRiseDbPerSecond: Double, floorRange: ClosedRange<Int>,
        digitalSilenceDb: Int, minSpeech: Duration, finalizeAfter: Duration, endpointAfter: Duration?
    ) {
        self.marginDb = marginDb
        self.initialFloorDb = initialFloorDb
        self.floorRiseDbPerSecond = floorRiseDbPerSecond
        self.floorRange = floorRange
        self.digitalSilenceDb = digitalSilenceDb
        self.minSpeech = minSpeech
        self.finalizeAfter = finalizeAfter
        self.endpointAfter = endpointAfter
    }

    /// Non-positive values take the documented defaults; an endpoint not after the finalize point (or
    /// non-positive) is release-only.
    public func validated() -> EndpointConfig {
        let standard = Self.standard
        var config = self
        if config.finalizeAfter <= .zero { config.finalizeAfter = standard.finalizeAfter }
        if config.minSpeech <= .zero { config.minSpeech = standard.minSpeech }
        if config.marginDb <= 0 { config.marginDb = standard.marginDb }
        if !(config.floorRiseDbPerSecond >= 0) { config.floorRiseDbPerSecond = standard.floorRiseDbPerSecond }
        if let endpoint = config.endpointAfter, endpoint <= .zero || endpoint <= config.finalizeAfter {
            config.endpointAfter = nil
        }
        // The extension only ever lengthens the endpoint.
        if let longer = config.unfinishedEndpointAfter, longer <= (config.endpointAfter ?? .zero) {
            config.unfinishedEndpointAfter = nil
        }
        return config
    }
}

/// The trailing-pause detector (F094): chunk levels in, decisions out, in audio time only. Every doubt
/// (an unknown level, loud noise, a missed pause) leans to "no endpoint": the release still ends the
/// utterance.
public struct PauseDetector: Sendable {
    public enum Decision: Sendable, Equatable {
        case none, finalize, endpoint
    }

    public struct Observation: Sendable, Equatable {
        public var isSpeech: Bool
        public var decision: Decision
    }

    private let config: EndpointConfig
    public private(set) var floorDb: Double
    public private(set) var speechUs: Int64 = 0
    public private(set) var silenceUs: Int64 = 0
    /// Whether the last chunk counted as speech had a known level.
    public private(set) var lastSpeechLevelKnown = false
    private var finalizedThisPause = false

    public init(config: EndpointConfig) {
        self.config = config
        floorDb = Self.clamp(Double(config.initialFloorDb), config.floorRange)
    }

    /// One chunk of `durationUs` audio. `hasText` says whether the recognizer has heard words yet; `unfinished`
    /// (read only once the base endpoint is reached, and only when an extension is configured) whether those
    /// words sound unfinished, which waits for `unfinishedEndpointAfter` instead.
    public mutating func observe(
        level: Int?, durationUs: Int64, hasText: Bool, unfinished: () -> Bool = { false }
    ) -> Observation {
        let isSpeech = classify(level, durationUs: durationUs)
        if isSpeech {
            speechUs += durationUs
            silenceUs = 0
            finalizedThisPause = false
            lastSpeechLevelKnown = level != nil
            return Observation(isSpeech: true, decision: .none)
        }
        guard speechUs >= Self.micros(config.minSpeech) else {
            return Observation(isSpeech: false, decision: .none)
        }
        silenceUs += durationUs
        if let endpoint = config.endpointAfter, silenceUs >= Self.micros(endpoint), hasText {
            let waitLonger =
                config.unfinishedEndpointAfter.map { silenceUs < Self.micros($0) && unfinished() } ?? false
            if !waitLonger { return Observation(isSpeech: false, decision: .endpoint) }
        }
        if silenceUs >= Self.micros(config.finalizeAfter), !finalizedThisPause {
            finalizedThisPause = true
            return Observation(isSpeech: false, decision: .finalize)
        }
        return Observation(isSpeech: false, decision: .none)
    }

    /// Unknown is speech; digital silence is silence that never moves the floor; otherwise compare with the
    /// floor before this chunk, then let a quiet chunk move the floor (down at once, up slowly).
    private mutating func classify(_ level: Int?, durationUs: Int64) -> Bool {
        guard let level else { return true }
        if level <= config.digitalSilenceDb { return false }
        let value = Double(level)
        if value >= floorDb + Double(config.marginDb) { return true }
        let rise = config.floorRiseDbPerSecond * Double(durationUs) / 1_000_000
        let next = value < floorDb ? value : floorDb + min(value - floorDb, rise)
        floorDb = Self.clamp(next, config.floorRange)
        return false
    }

    private static func clamp(_ value: Double, _ range: ClosedRange<Int>) -> Double {
        min(Double(range.upperBound), max(Double(range.lowerBound), value))
    }

    static func micros(_ duration: Duration) -> Int64 {
        let parts = duration.components
        return parts.seconds * 1_000_000 + parts.attoseconds / 1_000_000_000_000
    }
}
