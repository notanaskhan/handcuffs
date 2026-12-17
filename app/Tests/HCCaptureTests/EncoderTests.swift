import CoreGraphics
import Foundation
import HCCapture
import HCCaptureTestSupport
import ImageIO
import Testing

/// Test step 1, "FakeCapture frames -> encoded size and dimensions within bounds" (encoder half).
extension HCCaptureTests {
    private static let maxBytes = 409_600

    private static func encoded(_ image: CGImage, limits: CaptureLimits = .standard) throws -> EncodedJPEG {
        try FrameEncoder.encode(image, limits: limits)
    }

    @Test func noiseFrameIsDownscaledAndSteppedDownUnderTheCap() throws {
        let jpeg = try Self.encoded(SyntheticFrames.noise(2880, 1800))
        let decoded = try decode(jpeg.data)
        #expect(decoded.width == 1280 && decoded.height == 800)
        #expect(jpeg.pixelWidth == 1280 && jpeg.pixelHeight == 800)
        #expect(jpeg.data.count <= Self.maxBytes)
        #expect(jpeg.quality < 0.6)
        print("F074 evidence: noise 2880x1800 -> \(jpeg.data.count) bytes at q \(jpeg.quality)")
    }

    @Test func uiFrameFitsAtTheFirstQuality() throws {
        let jpeg = try Self.encoded(SyntheticFrames.ui(2880, 1800))
        let decoded = try decode(jpeg.data)
        #expect(decoded.width == 1280 && decoded.height == 800)
        #expect(jpeg.data.count <= Self.maxBytes)
        #expect(jpeg.quality == 0.6)
        print("F074 evidence: ui 2880x1800 -> \(jpeg.data.count) bytes at q \(jpeg.quality)")
    }

    @Test(arguments: [
        (2880, 1800, 1280, 800), (1800, 2880, 800, 1280), (3000, 1000, 1280, 427), (1280, 800, 1280, 800),
        (300, 200, 300, 200), (1, 5000, 1, 1280), (1280, 1280, 1280, 1280),
    ])
    func everyFrameDecodesWithinBounds(source: (Int, Int, Int, Int)) throws {
        let (w, h, ew, eh) = source
        let jpeg = try Self.encoded(SyntheticFrames.ui(w, h))
        let decoded = try decode(jpeg.data)
        #expect(decoded.width == ew && decoded.height == eh, "\(w)x\(h)")
        #expect(max(decoded.width, decoded.height) <= 1280)
        #expect(jpeg.data.count <= Self.maxBytes, "\(w)x\(h): \(jpeg.data.count)")
    }

    /// Full-resolution pixel noise is incompressible: 1280×1280 is about 417 KiB even at q 0.2
    /// (measured 2026-12-17). The cap holds by refusing, never by sending more.
    @Test func incompressibleNativeNoiseIsRefusedNotSentOverTheCap() {
        #expect(throws: EncodeError.tooLarge) {
            try FrameEncoder.encode(SyntheticFrames.noise(1280, 1280), limits: .standard)
        }
    }

    @Test func tinyByteCapRefusesAfterTheWholeLadder() throws {
        let limits = try CaptureLimits(maxBytes: 1024)
        var tried: [Double] = []
        #expect(throws: EncodeError.tooLarge) {
            try FrameEncoder.encode(SyntheticFrames.noise(2880, 1800), limits: limits) { tried.append($0) }
        }
        #expect(tried == [0.6, 0.45, 0.3, 0.2])
    }

    @Test func ladderStopsAtTheFirstQualityThatFits() throws {
        var tried: [Double] = []
        _ = try FrameEncoder.encode(SyntheticFrames.ui(1280, 800), limits: .standard) { tried.append($0) }
        #expect(tried == [0.6])
    }

    @Test func jpegCarriesNoMetadataOrThumbnail() throws {
        let decoded = try decode(try Self.encoded(SyntheticFrames.ui(640, 400)).data)
        #expect(decoded.count == 1)
        for key in [
            kCGImagePropertyGPSDictionary, kCGImagePropertyTIFFDictionary, kCGImagePropertyIPTCDictionary,
            kCGImagePropertyMakerAppleDictionary,
        ] {
            #expect(decoded.properties[key as String] == nil, "\(key)")
        }
        let exif = (decoded.properties[kCGImagePropertyExifDictionary as String] as? [String: Any]) ?? [:]
        let allowed: Set<String> = [
            kCGImagePropertyExifPixelXDimension as String, kCGImagePropertyExifPixelYDimension as String,
            kCGImagePropertyExifColorSpace as String,
        ]
        #expect(Set(exif.keys).isSubset(of: allowed), "\(exif.keys)")
        #expect((decoded.properties["HasThumbnail"] as? Bool) != true)
    }

    /// Rev 2: encoding runs after the last budget check, so it is bounded on its own: the whole ladder
    /// plus one redraw. Minimum of 3 runs so a loaded machine doesn't flake it.
    @Test func fullLadderEncodeIsBoundedInWallTime() throws {
        let image = SyntheticFrames.noise(2880, 1800)
        let limits = try CaptureLimits(maxBytes: 1024)
        let clock = ContinuousClock()
        var best = Duration.seconds(60)
        for _ in 0..<3 {
            let start = clock.now
            _ = try? FrameEncoder.encode(image, limits: limits)
            best = min(best, start.duration(to: clock.now))
        }
        // Security review LOW 4: 139 ms was seen under load against the old 150 ms bound. 400 ms still
        // catches a runaway ladder (unbounded retries, repeated redraws) while tolerating a busy machine.
        #expect(best <= .milliseconds(400), "\(best)")
        print("F074 evidence: full-ladder encode of 2880x1800 noise, min of 3: \(best)")
    }

    @Test func limitsRejectBadValues() {
        #expect(throws: CaptureLimitsError.self) { try CaptureLimits(maxLongEdge: 0) }
        #expect(throws: CaptureLimitsError.self) { try CaptureLimits(maxLongEdge: 1281) }
        #expect(throws: CaptureLimitsError.self) { try CaptureLimits(qualities: []) }
        #expect(throws: CaptureLimitsError.self) { try CaptureLimits(qualities: [0.6, 0.6]) }
        #expect(throws: CaptureLimitsError.self) { try CaptureLimits(qualities: [0.3, 0.6]) }
        #expect(throws: CaptureLimitsError.self) { try CaptureLimits(qualities: [1.0]) }
        #expect(throws: CaptureLimitsError.self) { try CaptureLimits(qualities: [0]) }
        #expect(throws: CaptureLimitsError.self) { try CaptureLimits(maxBytes: 0) }
        #expect(throws: CaptureLimitsError.self) { try CaptureLimits(budget: .zero) }
        let standard = CaptureLimits.standard
        #expect(standard.maxLongEdge == 1280)
        #expect(standard.qualities == [0.6, 0.45, 0.3, 0.2])
        #expect(standard.maxBytes == 409_600)
        #expect(standard.budget == .milliseconds(250))
    }
}
