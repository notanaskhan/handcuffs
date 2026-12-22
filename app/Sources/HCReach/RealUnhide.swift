import AppKit
import Foundation

// reach-any (ADR 0070): the one call site that unhides an app. BringForwardScan lets only this file name the API,
// once. Docs checked 2026-12-22 (SDK 27.3 NSRunningApplication.h; developer.apple.com):
// - unhide(): "Attempts to unhide the receiver … YES if the request to hide or unhide was successfully sent, NO if
//   not (for example, if the application has quit, or is of a type that cannot be unhidden)."
//   https://developer.apple.com/documentation/appkit/nsrunningapplication/unhide()

enum RealUnhide {
    /// Unhides the live process `pid` only when it is still `bundleID`; true when the request was sent.
    static func request(pid: Int32, bundleID: String) -> Bool {
        guard let app = NSRunningApplication(processIdentifier: pid), !app.isTerminated,
            app.bundleIdentifier == bundleID
        else { return false }
        return app.unhide()
    }
}
