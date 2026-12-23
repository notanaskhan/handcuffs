import CoreGraphics
import Foundation
import ScreenCaptureKit

// The real `CaptureBackend` (F074, ADR 0015). Compiled and type-checked; never run by tests (it needs
// the window server and Screen Recording). The only file in the repo that references ScreenCaptureKit
// (guardrail). Reports facts only; never prompts, never reads window titles, never writes files.
//
// Apple docs, checked 2026-12-17 (doc JSON); the SDK here is macOS 15.5, the package floor macOS 26:
// - CGPreflightScreenCaptureAccess() (10.15+): checks without prompting. We never call the request
//   variant. https://developer.apple.com/documentation/coregraphics/cgpreflightscreencaptureaccess()
// - SCShareableContent.excludingDesktopWindows(_:onScreenWindowsOnly:) (12.3+), info(for:) (14.0+),
//   excludingDesktopWindows(_:onScreenWindowsOnlyAbove:) (12.3+):
//   https://developer.apple.com/documentation/screencapturekit/scshareablecontent
// - SCWindow windowID / owningApplication / frame / isOnScreen / windowLayer (12.3+):
//   https://developer.apple.com/documentation/screencapturekit/scwindow
// - SCContentFilter(desktopIndependentWindow:) (12.3+) "captures only the specified window", so our own
//   overlay and any window above the target are never composited in; pointPixelScale (14.0+):
//   https://developer.apple.com/documentation/screencapturekit/sccontentfilter/init(desktopindependentwindow:)
// - SCStreamConfiguration width/height, scalesToFit ("used during independent window capture"),
//   preservesAspectRatio, showsCursor (on by default), ignoreShadowsSingleWindow, shouldBeOpaque,
//   includeChildWindows (14.2+): https://developer.apple.com/documentation/screencapturekit/scstreamconfiguration
// - SCScreenshotManager.captureImage(contentFilter:configuration:) async throws -> CGImage (14.0+):
//   https://developer.apple.com/documentation/screencapturekit/scscreenshotmanager
// - SCStreamError.Code.userDeclined: "the user didn't grant Screen Recording permission":
//   https://developer.apple.com/documentation/screencapturekit/scstreamerror/code/userdeclined

public final class RealCaptureBackend: CaptureBackend, DisplayCaptureBackend, @unchecked Sendable {
    private let lock = NSLock()
    /// The latest listing's windows by id; replaced on every `windows()` call.
    private var listed: [UInt32: SCWindow] = [:]

    public init() {}

    public func screenRecordingGranted() -> Bool {
        CGPreflightScreenCaptureAccess()
    }

    /// Preflights itself (security review LOW 3): listing is what can raise the TCC prompt, so it never
    /// runs without the permission, even if a caller skipped `screenRecordingGranted()`.
    public func windows() async throws(CaptureBackendError) -> [CaptureWindow] {
        guard CGPreflightScreenCaptureAccess() else { throw .permissionDenied }
        let content: SCShareableContent
        do {
            content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
        } catch {
            throw Self.mapped(error)
        }
        var byID: [UInt32: SCWindow] = [:]
        let facts = content.windows.map { window in
            byID[window.windowID] = window
            let owner = window.owningApplication
            return CaptureWindow(
                windowID: window.windowID, ownerPID: owner.map { $0.processID },
                ownerBundleID: owner.map { $0.bundleIdentifier }, frame: Self.rect(window.frame),
                isOnScreen: window.isOnScreen, layer: window.windowLayer)
        }
        lock.withLock { listed = byID }
        return facts
    }

    public func pointPixelScale(windowID: UInt32) throws(CaptureBackendError) -> Double {
        guard let window = lock.withLock({ listed[windowID] }) else { throw .windowGone }
        let info = SCShareableContent.info(for: SCContentFilter(desktopIndependentWindow: window))
        let scale = Double(info.pointPixelScale)
        guard scale.isFinite, (0.5...8).contains(scale) else { throw .failed(code: 0) }
        return scale
    }

    public func capture(windowID: UInt32, pixelWidth: Int, pixelHeight: Int) async throws(CaptureBackendError)
        -> CGImage
    {
        guard let window = lock.withLock({ listed[windowID] }) else { throw .windowGone }
        let filter = SCContentFilter(desktopIndependentWindow: window)
        let config = SCStreamConfiguration()
        config.width = pixelWidth
        config.height = pixelHeight
        config.scalesToFit = true
        config.preservesAspectRatio = true
        config.showsCursor = false
        config.ignoreShadowsSingleWindow = true
        config.shouldBeOpaque = true
        config.includeChildWindows = true
        do {
            return try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
        } catch {
            throw Self.mapped(error)
        }
    }

    /// Frames (points, top-left origin) of the on-screen windows above `windowID`, for the manual
    /// occlusion check. Frames only: no ids, owners or titles.
    public func windowsAbove(windowID: UInt32) async throws(CaptureBackendError) -> [CaptureRect] {
        guard CGPreflightScreenCaptureAccess() else { throw .permissionDenied }
        guard let window = lock.withLock({ listed[windowID] }) else { throw .windowGone }
        do {
            let content = try await SCShareableContent.excludingDesktopWindows(
                true, onScreenWindowsOnlyAbove: window)
            return content.windows.map { Self.rect($0.frame) }
        } catch {
            throw Self.mapped(error)
        }
    }

    // MARK: - vision-core: full-display capture (docs/design/vision-first.md § 6)
    // Docs (checked 2026-12-23): SCContentFilter(display:excludingApplications:exceptingWindows:) (12.3+)
    // https://developer.apple.com/documentation/screencapturekit/sccontentfilter/init(display:excludingapplications:exceptingwindows:)
    // SCDisplay displayID / frame (12.3+): https://developer.apple.com/documentation/screencapturekit/scdisplay
    // SCStreamConfiguration.sourceRect (12.3+, display-local points):
    // https://developer.apple.com/documentation/screencapturekit/scstreamconfiguration/sourcerect

    public func mainDisplay() async throws(CaptureBackendError) -> DisplayFacts? {
        let content = try await displayContent()
        let main = CGMainDisplayID()
        guard let display = content.displays.first(where: { $0.displayID == main }) ?? content.displays.first
        else { return nil }
        return DisplayFacts(displayID: display.displayID, frame: Self.rect(display.frame))
    }

    public func captureDisplay(
        _ displayID: UInt32, size: PixelSize, source: CaptureRect?, excluded: @Sendable (String) -> Bool
    ) async throws(CaptureBackendError) -> CGImage {
        let content = try await displayContent()
        guard let display = content.displays.first(where: { $0.displayID == displayID }) else {
            throw .windowGone
        }
        let own = getpid()  // the client itself (the overlay cursor) may run without a bundle id
        let apps = content.applications.filter { excluded($0.bundleIdentifier) || $0.processID == own }
        let filter = SCContentFilter(display: display, excludingApplications: apps, exceptingWindows: [])
        let config = SCStreamConfiguration()
        config.width = size.width
        config.height = size.height
        config.scalesToFit = true
        config.preservesAspectRatio = true
        config.showsCursor = false
        if let source {
            config.sourceRect = CGRect(x: source.x, y: source.y, width: source.w, height: source.h)
        }
        do {
            return try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
        } catch {
            throw Self.mapped(error)
        }
    }

    private func displayContent() async throws(CaptureBackendError) -> SCShareableContent {
        guard CGPreflightScreenCaptureAccess() else { throw .permissionDenied }
        do {
            return try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        } catch {
            throw Self.mapped(error)
        }
    }

    private static func rect(_ frame: CGRect) -> CaptureRect {
        CaptureRect(
            x: Double(frame.origin.x), y: Double(frame.origin.y), w: Double(frame.size.width),
            h: Double(frame.size.height))
    }

    private static func mapped(_ error: any Error) -> CaptureBackendError {
        let error = error as NSError
        if error.domain == SCStreamErrorDomain, error.code == SCStreamError.Code.userDeclined.rawValue {
            return .permissionDenied
        }
        return .failed(code: error.code)
    }
}
