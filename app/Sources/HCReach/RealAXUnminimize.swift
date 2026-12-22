import ApplicationServices
import Foundation

// reach-any (ADR 0069): the one call site that un-minimizes a window. It sets `AXMinimized = false` on the first
// minimized window of the one app element it is given, and nothing else (no move, no resize, no raise: the
// activator raises). BringForwardScan lets only this file name the setter, once. Docs checked 2026-12-22 (SDK 27.3
// AXAttributeConstants.h; developer.apple.com):
// - kAXMinimizedAttribute: "Whether the window is minimized … writable"
//   https://developer.apple.com/documentation/applicationservices/kaxminimizedattribute
// - AXUIElementSetAttributeValue:
//   https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
// - AXUIElementSetMessagingTimeout (per element):
//   https://developer.apple.com/documentation/applicationservices/1462085-axuielementsetmessagingtimeout

enum RealAXUnminimize {
    /// Element messaging timeout for each element (seconds).
    static let timeout: Float = 0.050
    /// At most this many windows are looked at.
    static let maxWindows = 8

    /// True when one minimized window of `pid` accepted `AXMinimized = false`.
    static func unminimize(pid: Int32) -> Bool {
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, timeout) == .success else { return false }
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(app, kAXWindowsAttribute as CFString, &value) == .success,
            let list = value as? [AnyObject]
        else { return false }
        let window = list.prefix(maxWindows).lazy.compactMap { item -> AXUIElement? in
            guard CFGetTypeID(item) == AXUIElementGetTypeID() else { return nil }
            let element = item as! AXUIElement
            guard AXUIElementSetMessagingTimeout(element, timeout) == .success else { return nil }
            var flag: CFTypeRef?
            guard
                AXUIElementCopyAttributeValue(element, kAXMinimizedAttribute as CFString, &flag) == .success,
                let minimized = flag as? Bool, minimized
            else { return nil }
            return element
        }.first
        guard let window else { return false }
        return AXUIElementSetAttributeValue(window, kAXMinimizedAttribute as CFString, kCFBooleanFalse)
            == .success
    }
}
