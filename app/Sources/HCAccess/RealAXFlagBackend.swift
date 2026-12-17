import ApplicationServices
import Foundation

// F065 (ADR 0017): the only file in the repo that writes to another app's accessibility tree. Compiled and
// type-checked; never called by tests. It writes exactly one attribute, `AXManualAccessibility`, on the
// application element, to true or false, and nothing else.
// Docs (checked 2026-12-17):
// - Electron: "assistive technology can toggle accessibility by setting the AXManualAccessibility attribute
//   programmatically". https://www.electronjs.org/docs/latest/tutorial/accessibility
// - Electron's handler is a request counter (true +1, false -1, tree enabled 2.0 s later while > 0):
//   https://github.com/electron/electron/blob/main/shell/browser/mac/electron_application.mm (v45.8.1)
// - https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
// - https://developer.apple.com/documentation/applicationservices/1460720-axisprocesstrusted
// - https://developer.apple.com/documentation/applicationservices/1459374-axuielementcreateapplication
// - https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout

public struct RealAXFlagBackend: AXFlagBackend {
    /// The attribute Electron reads (it has no public constant).
    static let attribute = "AXManualAccessibility"
    /// The per-element messaging timeout, as for the walk.
    static let timeout: Float = 0.15

    public init() {}

    public func isTrusted() -> Bool {
        AXIsProcessTrusted()
    }

    public func setManualAccessibility(pid: Int32, on: Bool) -> AXFlagResult {
        guard pid > 0 else { return .unsupported(AXError.illegalArgument.rawValue) }
        let app = AXUIElementCreateApplication(pid)
        let timeout = AXUIElementSetMessagingTimeout(app, Self.timeout)
        guard timeout == .success else { return AXFlagResult.from(code: timeout.rawValue) }
        let value: CFBoolean = on ? kCFBooleanTrue : kCFBooleanFalse
        let error = AXUIElementSetAttributeValue(app, Self.attribute as CFString, value)
        return AXFlagResult.from(code: error.rawValue)
    }
}
