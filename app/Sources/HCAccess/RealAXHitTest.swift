import ApplicationServices
import Foundation

// pointer-click (ADR 0071): the one AX hit-test, for the real-pointer click fallback's check that the element
// under the click point is the target (or within the same control). Compiled, never called by tests. Read-only:
// it performs no action and sets no attribute; it never uses the system-wide element (the window list decides
// what is on top; this asks only the target app).
// Docs (checked 2026-12-23, developer.apple.com):
// - AXUIElementCopyElementAtPosition (macOS 10.2+): "the accessibility object at the specified position in
//   top-left relative screen coordinates"; hit-testing follows window z-order; given an application element
//   the test is limited to that application. kAXErrorNoValue: nothing there.
//   https://developer.apple.com/documentation/applicationservices/1462077-axuielementcopyelementatposition
// - AXUIElementSetMessagingTimeout (per element reference).
//   https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout
public struct RealAXHitTest: Sendable {
    public init() {}

    /// The element of `pid` at (x, y), or nil (nothing there, an error, or a timeout).
    public func element(pid: Int32, x: Double, y: Double, timeout: Double) -> AXNode? {
        guard pid > 0, x.isFinite, y.isFinite else { return nil }
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, Float(timeout)) == .success else { return nil }
        var found: AXUIElement?
        guard AXUIElementCopyElementAtPosition(app, Float(x), Float(y), &found) == .success, let found else {
            return nil
        }
        _ = AXUIElementSetMessagingTimeout(found, Float(timeout))
        return AXNode(AXElementHandle(element: found))
    }
}
