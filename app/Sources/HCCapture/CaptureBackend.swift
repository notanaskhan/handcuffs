import CoreGraphics
import Foundation

// HCCapture (F074): single-window capture behind a small seam (plan.md § 2.2). No HC dependencies.
// Backends report facts; `CapturePolicy` decides; `CaptureService` runs the stages and times them.

/// A rectangle in points (window frames) with the window server's top-left origin.
public struct CaptureRect: Sendable, Equatable {
    public var x: Double
    public var y: Double
    public var w: Double
    public var h: Double

    public init(x: Double, y: Double, w: Double, h: Double) {
        self.x = x
        self.y = y
        self.w = w
        self.h = h
    }
}

/// One capturable window, as the OS reports it. Raw facts only, and never a title.
public struct CaptureWindow: Sendable, Equatable {
    public var windowID: UInt32
    /// nil when the window has no owning application.
    public var ownerPID: Int32?
    public var ownerBundleID: String?
    public var frame: CaptureRect
    public var isOnScreen: Bool
    /// Window-server layer; 0 is the normal application window layer.
    public var layer: Int

    public init(
        windowID: UInt32, ownerPID: Int32?, ownerBundleID: String?, frame: CaptureRect, isOnScreen: Bool,
        layer: Int
    ) {
        self.windowID = windowID
        self.ownerPID = ownerPID
        self.ownerBundleID = ownerBundleID
        self.frame = frame
        self.isOnScreen = isOnScreen
        self.layer = layer
    }
}

/// What a backend call can fail with. Codes only, never a message string.
public enum CaptureBackendError: Error, Equatable, Sendable {
    /// Screen Recording is not granted (`SCStreamError.Code.userDeclined`).
    case permissionDenied
    /// The window is not in the backend's latest listing any more.
    case windowGone
    case failed(code: Int)
}

/// The OS seam. Implementations make no decisions and never prompt for permission.
public protocol CaptureBackend: Sendable {
    /// Whether Screen Recording is granted, without prompting.
    func screenRecordingGranted() -> Bool
    /// Every capturable window (on screen or not), with facts only.
    func windows() async throws(CaptureBackendError) -> [CaptureWindow]
    /// Points-to-pixels scale of one listed window. Called only for the window the policy selected.
    func pointPixelScale(windowID: UInt32) throws(CaptureBackendError) -> Double
    /// One window rendered at `pixelWidth` × `pixelHeight` (already fitted by `CaptureSizing`).
    func capture(windowID: UInt32, pixelWidth: Int, pixelHeight: Int) async throws(CaptureBackendError)
        -> CGImage
}
