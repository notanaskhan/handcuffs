import Foundation
import HCAudio
import Testing

/// F094: the per-chunk level, whole dBFS (pure math over synthetic samples).
extension HCAudioTests {
    private static func level(_ samples: [Float]) -> Int? {
        samples.withUnsafeBufferPointer { AudioLevel.dbfs(float: $0) }
    }

    private static func level16(_ samples: [Int16]) -> Int? {
        samples.withUnsafeBufferPointer { AudioLevel.dbfs(int16: $0) }
    }

    /// 440 Hz at 16 kHz: 1600 samples hold exactly 44 cycles, so the RMS is amplitude / √2.
    private static func sine(_ amplitude: Float) -> [Float] {
        (0..<1600).map { amplitude * Float(sin(2 * Double.pi * 440 * Double($0) / 16_000)) }
    }

    @Test func levelsAreWholeDbfs() {
        #expect(Self.level((0..<1600).map { $0 % 2 == 0 ? 1 : -1 }) == 0)
        #expect(Self.level(Self.sine(1)) == -3)
        #expect(Self.level(Self.sine(0.01)) == -43)
        #expect(Self.level16((0..<1600).map { $0 % 2 == 0 ? 32767 : -32767 }) == 0)
        #expect(Self.level16([Int16.min, Int16.min]) == 0)
        #expect(Self.level16((0..<1600).map { $0 % 2 == 0 ? 328 : -328 }) == -40)
        #expect(Self.level(Array(repeating: 0, count: 1600)) == -120)
        #expect(Self.level16(Array(repeating: 0, count: 1600)) == -120)
        #expect(AudioLevel.silence == -120)
    }

    @Test func oddBuffersHaveNoLevelOrAreClamped() {
        #expect(Self.level([]) == nil)
        #expect(Self.level16([]) == nil)
        #expect(Self.level([0.1, .nan]) == nil)
        #expect(Self.level([0.1, .infinity]) == nil)
        #expect(Self.level([0.1, -.infinity]) == nil)
        // Over-range floats never read above full scale; vanishing ones never below the sentinel.
        #expect(Self.level(Array(repeating: 4, count: 10)) == 0)
        #expect(Self.level(Array(repeating: 1e-9, count: 10)) == -120)
    }
}
