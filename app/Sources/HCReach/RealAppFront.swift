import ApplicationServices
import Foundation

// Whether one app says it is frontmost (F052 contract Rev 7, ADR 0024). Compiled and type-checked; never
// called by tests (needs Accessibility). Read-only: `AXFrontmost` is only read here, never written (writes
// are banned everywhere in the bring-forward code by BringForwardScan).
//
// Why: in the live Stage Manager run (2026-12-17) every system-wide focused-app read came back unknown while
// FixtureApp moved from the strip to the stage. That read can't be given a timeout without changing the
// timeout for the whole process (AXUIElement.h), so a slow answer is abandoned after 50 ms and every later
// read returns unknown until it finishes (RealFrontmost). The per-app element can carry its own timeout:
// "Setting the timeout on another accessibility object sets it only for that object".
// - kAXFrontmostAttribute ("AXFrontmost", application element, AXAttributeConstants.h, SDK 27.3):
//   https://developer.apple.com/documentation/applicationservices/kaxfrontmostattribute
// - AXUIElementCreateApplication / AXUIElementSetMessagingTimeout (per element):
//   https://developer.apple.com/documentation/applicationservices/1459374-axuielementcreateapplication
//   https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout

/// The per-app frontmost read: a fresh application element, its own 50 ms timeout, one attribute read.
public struct RealAppFront: Sendable {
    public static let timeout: Float = 0.050

    public init() {}

    /// true or false as the app reports it; nil on any error, a timeout, or a non-boolean value.
    public func isFrontmost(pid: Int32) -> Bool? {
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, Self.timeout) == .success else { return nil }
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(app, kAXFrontmostAttribute as CFString, &value) == .success,
            let value, CFGetTypeID(value) == CFBooleanGetTypeID()
        else { return nil }
        return CFBooleanGetValue(unsafeDowncast(value, to: CFBoolean.self))
    }
}
