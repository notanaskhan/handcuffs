import CoreGraphics
import Foundation
import HCCapture

/// A scripted `CaptureBackend` (plan § 9 "FakeCapture"). Records every call; can advance a manual clock
/// per call; never touches the screen or TCC.
public final class FakeCaptureBackend: CaptureBackend, @unchecked Sendable {
    public enum Call: Equatable, Sendable {
        case preflight
        case list
        case scale(UInt32)
        case capture(UInt32, Int, Int)
    }

    private let lock = NSLock()
    private var log: [Call] = []

    public var granted = true
    public var windowList: [CaptureWindow] = []
    /// Point-to-pixel scale per window; 2.0 when absent.
    public var scales: [UInt32: Double] = [:]
    public var listError: CaptureBackendError?
    public var scaleError: CaptureBackendError?
    public var captureError: CaptureBackendError?
    /// The image for a capture; by default a UI-like frame at exactly the requested size.
    public var image: @Sendable (UInt32, Int, Int) -> CGImage = { _, width, height in
        SyntheticFrames.ui(width, height)
    }
    /// Clock advanced on `windows()` and `capture()` by these durations.
    public var clock: ManualCaptureClock?
    public var listTakes: Duration = .zero
    public var captureTakes: Duration = .zero

    public init() {}

    public var calls: [Call] { lock.withLock { log } }

    private func record(_ call: Call) {
        lock.withLock { log.append(call) }
    }

    public func screenRecordingGranted() -> Bool {
        record(.preflight)
        return granted
    }

    public func windows() async throws(CaptureBackendError) -> [CaptureWindow] {
        record(.list)
        clock?.advance(by: listTakes)
        if let listError { throw listError }
        return windowList
    }

    public func pointPixelScale(windowID: UInt32) throws(CaptureBackendError) -> Double {
        record(.scale(windowID))
        if let scaleError { throw scaleError }
        return scales[windowID] ?? 2.0
    }

    public func capture(windowID: UInt32, pixelWidth: Int, pixelHeight: Int) async throws(CaptureBackendError)
        -> CGImage
    {
        record(.capture(windowID, pixelWidth, pixelHeight))
        clock?.advance(by: captureTakes)
        if let captureError { throw captureError }
        return image(windowID, pixelWidth, pixelHeight)
    }
}
