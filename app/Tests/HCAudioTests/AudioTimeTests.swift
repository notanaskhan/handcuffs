import HCAudio
import Testing

/// Rev 2 item 3: the CMTime mapping is pure and table-tested.
extension HCAudioTests {
    private static func raw(
        _ value: Int64, _ timescale: Int32, valid: Bool = true, indefinite: Bool = false,
        plusInfinity: Bool = false, minusInfinity: Bool = false
    ) -> RawTime {
        RawTime(
            value: value, timescale: timescale, isValid: valid, isIndefinite: indefinite,
            isPositiveInfinity: plusInfinity, isNegativeInfinity: minusInfinity)
    }

    @Test func numericTimesMapToMicroseconds() {
        #expect(AudioTime.micros(Self.raw(24_000, 16_000)) == .micros(1_500_000))
        #expect(AudioTime.micros(Self.raw(3, 1)) == .micros(3_000_000))
        #expect(AudioTime.micros(Self.raw(0, 48_000)) == .micros(0))
        // Rounded toward zero: 1 frame at 48 kHz is 20.83 µs.
        #expect(AudioTime.micros(Self.raw(1, 48_000)) == .micros(20))
        #expect(AudioTime.micros(RawTime(micros: 900_000)) == .micros(900_000))
    }

    @Test func nonNumericTimesAreNotNumbers() {
        #expect(AudioTime.micros(Self.raw(5, 1, valid: false)) == .nonNumeric)
        #expect(AudioTime.micros(Self.raw(5, 1, indefinite: true)) == .nonNumeric)
        #expect(AudioTime.micros(Self.raw(5, 1, plusInfinity: true)) == .nonNumeric)
        #expect(AudioTime.micros(Self.raw(5, 1, minusInfinity: true)) == .nonNumeric)
        #expect(AudioTime.micros(Self.raw(5, 0)) == .nonNumeric)
        #expect(AudioTime.micros(Self.raw(5, -1)) == .nonNumeric)
        #expect(AudioTime.micros(Self.raw(-1, 1)) == .nonNumeric)
    }

    @Test func overflowIsReportedNotWrapped() {
        #expect(AudioTime.micros(Self.raw(Int64.max, 1)) == .overflow)
        #expect(AudioTime.micros(Self.raw(Int64.max / 999_999, 1)) == .overflow)
        #expect(AudioTime.micros(Self.raw(Int64.max, 1_000_000)) == .micros(Int64.max))
    }
}
