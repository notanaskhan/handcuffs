import CoreGraphics
import Foundation
import HCCapture
import HCCaptureTestSupport
import ImageIO
import Testing

/// Every F074 test lives in this suite (extended across files), so `swift test --filter HCCaptureTests`
/// runs them all. Fakes and in-memory synthetic frames only: no screen capture, no TCC.
@Suite struct HCCaptureTests {}

/// Paths found from this file, so tests need no bundle or working directory.
enum CapturePaths {
    static let tests = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
    static let allTests = tests.deletingLastPathComponent()
    static let app = allTests.deletingLastPathComponent()
    static let allSources = app.appendingPathComponent("Sources")
}

enum Fixture {
    static let bundle = "dev.hcfixture.FixtureApp"
    static let pid: Int32 = 4242
    static let agent = "agt_cli"

    static func window(
        _ id: UInt32, pid: Int32? = Fixture.pid, bundle: String? = Fixture.bundle,
        frame: CaptureRect = CaptureRect(x: 100, y: 80, w: 1440, h: 900), onScreen: Bool = true,
        layer: Int = 0
    ) -> CaptureWindow {
        CaptureWindow(
            windowID: id, ownerPID: pid, ownerBundleID: bundle, frame: frame, isOnScreen: onScreen,
            layer: layer)
    }

    static func request(
        bundle: String = Fixture.bundle, pid: Int32? = Fixture.pid, windowID: UInt32? = nil,
        windowFrame: CaptureRect? = nil
    ) -> CaptureRequest {
        CaptureRequest(
            agent: agent, claim: CaptureClaim(bundleID: bundle, pid: pid), windowID: windowID,
            windowFrame: windowFrame)
    }

    /// A fake with one on-screen 1440×900-point window (2880×1800 pixels at scale 2).
    static func backend(_ windows: [CaptureWindow] = [window(7)]) -> FakeCaptureBackend {
        let fake = FakeCaptureBackend()
        fake.windowList = windows
        return fake
    }

    static func service(
        _ backend: FakeCaptureBackend, clock: ManualCaptureClock = ManualCaptureClock(),
        privacy: CapturePrivacy = .off, own: OwnProcesses = OwnProcesses(pids: [1], bundleIDs: []),
        limits: CaptureLimits = .standard
    ) -> CaptureService<FakeCaptureBackend, ManualCaptureClock> {
        CaptureService(backend: backend, clock: clock, privacy: privacy, own: own, limits: limits)
    }
}

/// Decoded JPEG facts.
struct Decoded {
    var width: Int
    var height: Int
    var properties: [String: Any]
    var count: Int
    var image: CGImage
}

func decode(_ data: Data) throws -> Decoded {
    let source = try #require(CGImageSourceCreateWithData(data as CFData, nil))
    #expect(CGImageSourceGetType(source) as String? == "public.jpeg")
    let image = try #require(CGImageSourceCreateImageAtIndex(source, 0, nil))
    let properties = (CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [String: Any]) ?? [:]
    return Decoded(
        width: image.width, height: image.height, properties: properties,
        count: CGImageSourceGetCount(source), image: image)
}

extension CaptureOutcome {
    var frame: CapturedFrame? {
        if case .captured(let frame) = self { return frame }
        return nil
    }

    var refusal: CaptureRefusal? {
        if case .refused(let reason, _) = self { return reason }
        return nil
    }

    var span: CaptureSpan {
        switch self {
        case .captured(let frame): frame.span
        case .refused(_, let span): span
        }
    }
}
