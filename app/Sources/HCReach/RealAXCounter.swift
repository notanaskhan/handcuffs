import ApplicationServices

// Counts an app's AX windows. Compiled and type-checked; never called by tests (needs Accessibility).
// Read-only: the only setter is the per-element messaging timeout. Reports a raw count; no decisions
// (AXCountRead makes them).
//
// APIs (checked 2026-12-16 against the macOS 15.5 SDK headers HIServices/AXUIElement.h, AXError.h,
// AXAttributeConstants.h, re-checked 2026-12-17 against the macOS 27.3 SDK; host macOS 27.2.1, the client's
// floor is macOS 26):
// - AXIsProcessTrusted (never prompts; the header says not to cache the result, so it is read per call):
//   https://developer.apple.com/documentation/applicationservices/1460720-axisprocesstrusted
// - AXUIElementCreateApplication:
//   https://developer.apple.com/documentation/applicationservices/1459374-axuielementcreateapplication
// - AXUIElementSetMessagingTimeout (seconds, per element; 0 = use the global value):
//   https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout
// - AXUIElementGetAttributeValueCount on kAXWindowsAttribute ("AXWindows"):
//   https://developer.apple.com/documentation/applicationservices/1459066-axuielementgetattributevaluecoun
//   (kAXWindowsAttribute is defined in AXAttributeConstants.h)
// - AXError codes: https://developer.apple.com/documentation/applicationservices/axerror

/// The real `AXWindowCounter`: checks trust, sets the messaging timeout on the app element, then counts
/// `kAXWindowsAttribute`, all through `AXCountRead.count` (untrusted → `.apiDisabled` whatever the error).
public struct RealAXCounter: AXWindowCounter {
    public init() {}

    public func axWindowCount(pid: Int32, timeout: Double) throws(AXCountError) -> Int {
        let app = AXUIElementCreateApplication(pid)
        return try AXCountRead.count(
            trusted: { AXIsProcessTrusted() },
            setTimeout: { AXUIElementSetMessagingTimeout(app, Float(timeout)).rawValue },
            read: {
                var count: CFIndex = 0
                let error = AXUIElementGetAttributeValueCount(app, kAXWindowsAttribute as CFString, &count)
                return (error.rawValue, count)
            })
    }
}
