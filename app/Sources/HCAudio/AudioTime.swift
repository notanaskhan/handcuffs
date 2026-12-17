import Foundation

/// The fields of a media time, copied out by the real speech backend so pure code never names CoreMedia.
public struct RawTime: Sendable, Equatable {
    public var value: Int64
    public var timescale: Int32
    public var isValid: Bool
    public var isIndefinite: Bool
    public var isPositiveInfinity: Bool
    public var isNegativeInfinity: Bool

    public init(
        value: Int64, timescale: Int32, isValid: Bool, isIndefinite: Bool, isPositiveInfinity: Bool,
        isNegativeInfinity: Bool
    ) {
        self.value = value
        self.timescale = timescale
        self.isValid = isValid
        self.isIndefinite = isIndefinite
        self.isPositiveInfinity = isPositiveInfinity
        self.isNegativeInfinity = isNegativeInfinity
    }

    /// A plain numeric time in microseconds.
    public init(micros: Int64) {
        self.init(
            value: micros, timescale: 1_000_000, isValid: true, isIndefinite: false,
            isPositiveInfinity: false,
            isNegativeInfinity: false)
    }
}

public enum AudioTimeValue: Sendable, Equatable {
    case micros(Int64)
    /// Invalid, indefinite, ±infinity, a timescale ≤ 0, or before the utterance start.
    case nonNumeric
    /// The value doesn't fit in Int64 microseconds.
    case overflow
}

/// Pure mapping from a media time to whole microseconds, rounded toward zero (Rev 2 item 3).
public enum AudioTime {
    public static func micros(_ time: RawTime) -> AudioTimeValue {
        guard time.isValid, !time.isIndefinite, !time.isPositiveInfinity, !time.isNegativeInfinity,
            time.timescale > 0, time.value >= 0
        else { return .nonNumeric }
        let scale = Int64(time.timescale)
        // value × 10⁶ / scale without a 128-bit intermediate: whole units, then the remainder
        // (remainder < scale ≤ Int32.max, so remainder × 10⁶ fits).
        let (whole, remainder) = time.value.quotientAndRemainder(dividingBy: scale)
        let (wholeMicros, overflow) = whole.multipliedReportingOverflow(by: 1_000_000)
        guard !overflow else { return .overflow }
        let (total, sumOverflow) = wholeMicros.addingReportingOverflow(remainder * 1_000_000 / scale)
        guard !sumOverflow else { return .overflow }
        return .micros(total)
    }
}
