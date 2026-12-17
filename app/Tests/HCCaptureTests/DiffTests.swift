import CoreGraphics
import Foundation
import HCCapture
import HCCaptureTestSupport
import Testing

@testable import hc_capture_check

/// `FrameDiff` (the manual occlusion check's judge) and the tool's pure `--out` path rule.
extension HCCaptureTests {
    private static let magenta: (UInt8, UInt8, UInt8) = (255, 0, 255)

    @Test func identicalFramesAreSame() {
        let frame = SyntheticFrames.solid(320, 200, grey: 128)
        #expect(FrameDiff.grid(frame, frame) == .same)
    }

    @Test func oneChangedSquareDiffers() {
        let base = SyntheticFrames.solid(320, 320, grey: 200)
        let changed = SyntheticFrames.filled(base, x: 40, y: 40, width: 80, height: 80, rgb: (0, 0, 0))
        guard case .differs(let cells) = FrameDiff.grid(base, changed) else {
            Issue.record("expected differs")
            return
        }
        #expect(cells >= 1)
    }

    @Test func jpegRoundTripIsSame() throws {
        let source = SyntheticFrames.ui(640, 400)
        let jpeg = try FrameEncoder.encode(source, limits: .standard)
        #expect(FrameDiff.grid(source, try decode(jpeg.data).image) == .same)
    }

    @Test func differentSizesAreASizeMismatch() {
        #expect(
            FrameDiff.grid(SyntheticFrames.solid(10, 10, grey: 1), SyntheticFrames.solid(11, 10, grey: 1))
                == .sizeMismatch)
    }

    // MARK: - Occlusion verdicts (Rev 2 item 1): only cells fully inside the covered rect

    private static let covered = PixelRect(x: 128, y: 80, width: 384, height: 240)

    @Test func occludedContentCapturedWhenCoveredCellsMatchTheBase() {
        let base = SyntheticFrames.ui(640, 400)
        let verdict = FrameDiff.occlusion(
            base: base, occluded: base, region: Self.covered, occluder: Self.magenta)
        #expect(verdict.outcome == .captured)
        #expect(verdict.cells > 0)
    }

    @Test func occluderCompositedWhenCoveredCellsMatchItsColour() {
        let base = SyntheticFrames.ui(640, 400)
        let c = Self.covered
        let occluded = SyntheticFrames.filled(
            base, x: c.x, y: c.y, width: c.width, height: c.height, rgb: Self.magenta)
        let verdict = FrameDiff.occlusion(
            base: base, occluded: occluded, region: Self.covered, occluder: Self.magenta)
        #expect(verdict.outcome == .composited)
    }

    @Test func anythingElseIsInconclusive() {
        let base = SyntheticFrames.ui(640, 400)
        let other = SyntheticFrames.solid(640, 400, grey: 90)
        #expect(
            FrameDiff.occlusion(base: base, occluded: other, region: Self.covered, occluder: Self.magenta)
                .outcome == .inconclusive)
        // No cell fully inside a tiny rect.
        let tiny = PixelRect(x: 3, y: 3, width: 5, height: 5)
        #expect(
            FrameDiff.occlusion(base: base, occluded: base, region: tiny, occluder: Self.magenta).outcome
                == .inconclusive)
        // A base that is itself the occluder colour can't tell the two apart.
        let pink = SyntheticFrames.filled(base, x: 0, y: 0, width: 640, height: 400, rgb: Self.magenta)
        #expect(
            FrameDiff.occlusion(base: pink, occluded: pink, region: Self.covered, occluder: Self.magenta)
                .outcome == .inconclusive)
        #expect(
            FrameDiff.occlusion(
                base: base, occluded: SyntheticFrames.ui(320, 200), region: Self.covered,
                occluder: Self.magenta
            ).outcome == .inconclusive)
    }

    // MARK: - snap --out (Rev 2 optional item)

    @Test func outPathMustBeANewRelativePathUnderTheCurrentDirectory() {
        for good in ["a.jpg", "out/a.jpg", "./a.jpg"] { #expect(OutPath.isAllowed(good), "\(good)") }
        for bad in ["", "/tmp/a.jpg", "../a.jpg", "a/../../b.jpg", "~/a.jpg", "a/..", "x\0.jpg", "."] {
            #expect(!OutPath.isAllowed(bad), "\(bad)")
        }
    }
}
