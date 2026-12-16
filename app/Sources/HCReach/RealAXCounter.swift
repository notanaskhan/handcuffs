import ApplicationServices

// Counts an app's AX windows. Compiled and type-checked; never called by tests (needs Accessibility).
// Read-only: the only setter is the per-element messaging timeout. Reports a raw count; no decisions.
//
// APIs (checked 2026-12-16 against the macOS 15.5 SDK headers HIServices/AXUIElement.h, AXError.h,
// AXAttributeConstants.h; host macOS 27.2.1, the client's floor is macOS 26):
// - AXUIElementCreateApplication:
//   https://developer.apple.com/documentation/applicationservices/1459374-axuielementcreateapplication
// - AXUIElementSetMessagingTimeout (seconds, per element; 0 = use the global value):
//   https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout
// - AXUIElementGetAttributeValueCount on kAXWindowsAttribute ("AXWindows"):
//   https://developer.apple.com/documentation/applicationservices/1459066-axuielementgetattributevaluecoun
//   (kAXWindowsAttribute is defined in AXAttributeConstants.h)
// - kAXErrorAPIDisabled (-25211, "the accessibility API is disabled" = this process is not trusted):
//   https://developer.apple.com/documentation/applicationservices/axerror

/// The real `AXWindowCounter`: sets the messaging timeout on the app element, then counts
/// `kAXWindowsAttribute`. Unsupported / no value count as zero windows; `kAXErrorAPIDisabled` is
/// reported as `.apiDisabled`; any other error as `.failed`.
public struct RealAXCounter: AXWindowCounter {
    public init() {}

    public func axWindowCount(pid: Int32, timeout: Double) throws(AXCountError) -> Int {
        let app = AXUIElementCreateApplication(pid)
        let timeoutError = AXUIElementSetMessagingTimeout(app, Float(timeout))
        guard timeoutError == .success else { throw Self.error(timeoutError) }
        var count: CFIndex = 0
        let error = AXUIElementGetAttributeValueCount(app, kAXWindowsAttribute as CFString, &count)
        switch error {
        case .success: return max(0, count)
        case .attributeUnsupported, .noValue: return 0
        default: throw Self.error(error)
        }
    }

    static func error(_ error: AXError) -> AXCountError {
        error == .apiDisabled ? .apiDisabled : .failed(error.rawValue)
    }
}
