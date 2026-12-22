import ApplicationServices
import Foundation

// The ladder's first rung (ADR 0024 amendment, human decision 2026-12-22): ask the target app, through
// Accessibility, to become frontmost, then raise its main window. macOS refuses cooperative activation requested
// by a background process (the live bring_forward failures of 2026-12-22); an Accessibility client may set
// `AXFrontmost`. The engine still verifies the result by re-reading the frontmost app. BringForwardScan lets only
// this file name these four APIs, once each.
// Docs checked 2026-12-22 (SDK 27.3 headers; developer.apple.com):
// - AXUIElementSetAttributeValue: https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
// - kAXFrontmostAttribute: https://developer.apple.com/documentation/applicationservices/kaxfrontmostattribute
// - AXUIElementPerformAction / kAXRaiseAction:
//   https://developer.apple.com/documentation/applicationservices/1462091-axuielementperformaction
// - AXUIElementSetMessagingTimeout: https://developer.apple.com/documentation/applicationservices/1462085-axuielementsetmessagingtimeout

enum RealAXRaise {
    /// Element messaging timeout for this one app element (seconds).
    static let timeout: Float = 0.050

    /// True when the app accepted `AXFrontmost = true`. Raising the main window is best effort.
    static func raise(pid: Int32) -> Bool {
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, timeout) == .success else { return false }
        let set = AXUIElementSetAttributeValue(app, kAXFrontmostAttribute as CFString, kCFBooleanTrue)
        guard set == .success else { return false }
        var main: CFTypeRef?
        if AXUIElementCopyAttributeValue(app, kAXMainWindowAttribute as CFString, &main) == .success,
            let main, CFGetTypeID(main) == AXUIElementGetTypeID()
        {
            let window = main as! AXUIElement
            // The timeout is per element: set it on the window too, so a stalled app can't hold the client.
            if AXUIElementSetMessagingTimeout(window, timeout) == .success {
                _ = AXUIElementPerformAction(window, kAXRaiseAction as CFString)
            }
        }
        return true
    }
}
