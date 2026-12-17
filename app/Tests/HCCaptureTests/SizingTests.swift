import HCCapture
import Testing

/// `CaptureSizing.fit`: points × scale, long edge capped, never upscaled, nil on bad input.
extension HCCaptureTests {
    private static func fit(_ w: Double, _ h: Double, scale: Double = 1, max: Int = 1280) -> PixelSize? {
        CaptureSizing.fit(pointWidth: w, pointHeight: h, scale: scale, maxLongEdge: max)
    }

    @Test func fitCapsTheLongEdgeAndKeepsTheAspect() {
        #expect(Self.fit(1440, 900, scale: 2) == PixelSize(width: 1280, height: 800))
        #expect(Self.fit(2880, 1800) == PixelSize(width: 1280, height: 800))
        #expect(Self.fit(1800, 2880) == PixelSize(width: 800, height: 1280))
        #expect(Self.fit(3000, 1000) == PixelSize(width: 1280, height: 427))
        #expect(Self.fit(1, 5000) == PixelSize(width: 1, height: 1280))
        #expect(Self.fit(5000, 1) == PixelSize(width: 1280, height: 1))
    }

    @Test func fitNeverUpscales() {
        #expect(Self.fit(1280, 800) == PixelSize(width: 1280, height: 800))
        #expect(Self.fit(300, 200) == PixelSize(width: 300, height: 200))
        #expect(Self.fit(300, 200, scale: 2) == PixelSize(width: 600, height: 400))
        #expect(Self.fit(640, 400, scale: 2) == PixelSize(width: 1280, height: 800))
    }

    @Test func fitRoundsPointsTimesScale() {
        #expect(Self.fit(100.4, 50.6) == PixelSize(width: 100, height: 51))
        #expect(Self.fit(100.25, 50.25, scale: 2) == PixelSize(width: 201, height: 101))
    }

    @Test func fitRejectsEmptyNonFiniteAndHugeInput() {
        #expect(Self.fit(0, 100) == nil)
        #expect(Self.fit(100, 0) == nil)
        #expect(Self.fit(0.2, 100) == nil)
        #expect(Self.fit(-5, 100) == nil)
        #expect(Self.fit(.nan, 100) == nil)
        #expect(Self.fit(100, .infinity) == nil)
        #expect(Self.fit(100, 100, scale: .nan) == nil)
        #expect(Self.fit(100, 100, scale: 0) == nil)
        #expect(Self.fit(1_000_001, 100) == nil)
        #expect(Self.fit(100, 100, max: 0) == nil)
    }
}
