import AppKit
import Foundation

// reach-any (ADR 0070): the one call site that asks a running app to reopen. Opening the URL of an app that is
// already running doesn't start a second copy: Launch Services hands the running instance its reopen event
// ("rapp"), which AppKit apps answer through applicationShouldHandleReopen(_:hasVisibleWindows:) (by default a
// minimized window is restored or an untitled window made) and Electron apps through their `activate` event
// (usually "make a window when none is open"). Only the trusted copy (the launch path's `LaunchTrust`, injected)
// that is this very process is opened; any other copy is refused (nothing new may start here). BringForwardScan
// lets only this file name the API, once. Docs checked 2026-12-22 (SDK 27.3 NSWorkspace.h, NSApplication.h):
// - openApplication(at:configuration:completionHandler:): "If the app is already running … a reference to the
//   existing app is returned"
//   https://developer.apple.com/documentation/appkit/nsworkspace/openapplication(at:configuration:completionhandler:)
// - OpenConfiguration.activates / addsToRecentItems:
//   https://developer.apple.com/documentation/appkit/nsworkspace/openconfiguration
// - applicationShouldHandleReopen(_:hasVisibleWindows:):
//   https://developer.apple.com/documentation/appkit/nsapplicationdelegate/applicationshouldhandlereopen(_:hasvisiblewindows:)

enum RealReopen {
    /// True when the reopen request was sent to the running `pid` of `bundleID` at its trusted location.
    static func reopen(pid: Int32, bundleID: String, trusted: URL?) -> Bool {
        guard let trusted, let app = NSRunningApplication(processIdentifier: pid), !app.isTerminated,
            app.bundleIdentifier == bundleID, let running = app.bundleURL,
            same(running, trusted)
        else { return false }
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = true
        configuration.addsToRecentItems = false
        configuration.createsNewApplicationInstance = false
        let workspace = NSWorkspace.shared
        workspace.openApplication(at: trusted, configuration: configuration) { _, _ in }
        return true
    }

    /// The running bundle is the trusted one (both fully resolved).
    static func same(_ running: URL, _ trusted: URL) -> Bool {
        running.standardizedFileURL.resolvingSymlinksInPath().path
            == trusted.standardizedFileURL.resolvingSymlinksInPath().path
    }
}
