import ApplicationServices
import Foundation

// F065 (ADR 0017), ADR 0082: the only file in the repo that writes an app flag to another app's accessibility
// tree. Compiled and type-checked; never called by tests. It writes exactly two attributes, Electron's
// `AXManualAccessibility` and Chromium's `AXEnhancedUserInterface`, on the application element, to true or
// false, and reads them back, and nothing else.
// Docs (checked 2026-12-17):
// - Electron: "assistive technology can toggle accessibility by setting the AXManualAccessibility attribute
//   programmatically". https://www.electronjs.org/docs/latest/tutorial/accessibility
// - Electron's handler is a request counter (true +1, false -1, tree enabled 2.0 s later while > 0):
//   https://github.com/electron/electron/blob/main/shell/browser/mac/electron_application.mm (v45.8.1)
// - ADR 0082: Chromium builds its web accessibility tree when an assistive technology sets
//   `AXEnhancedUserInterface` on the app (it may answer with an error and still turn it on, so the lease
//   reads it back); VoiceOver sets it too, so one already on is never ours to turn off.
//   No public doc names the attribute: Chromium's app class handles it (chrome_browser_application_mac.mm,
//   `accessibilitySetValue:forAttribute:`); the live check confirms the effect (ADR 0082).
// - https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
// - https://developer.apple.com/documentation/applicationservices/1462085-axuielementcopyattributevalue
// - https://developer.apple.com/documentation/applicationservices/1460720-axisprocesstrusted
// - https://developer.apple.com/documentation/applicationservices/1459374-axuielementcreateapplication
// - https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout

public struct RealAXFlagBackend: AXFlagBackend {
    /// The attribute each flag writes (neither has a public constant).
    static func attribute(_ flag: AXAppFlag) -> String {
        switch flag {
        case .manualAccessibility: "AXManualAccessibility"
        case .enhancedUserInterface: "AXEnhancedUserInterface"
        }
    }
    /// The per-element messaging timeout, as for the walk.
    static let timeout: Float = 0.15

    public init() {}

    public func isTrusted() -> Bool {
        AXIsProcessTrusted()
    }

    public func set(_ flag: AXAppFlag, pid: Int32, on: Bool) -> AXFlagResult {
        guard pid > 0 else { return .unsupported(AXError.illegalArgument.rawValue) }
        let app = AXUIElementCreateApplication(pid)
        let timeout = AXUIElementSetMessagingTimeout(app, Self.timeout)
        guard timeout == .success else { return AXFlagResult.from(code: timeout.rawValue) }
        let value: CFBoolean = on ? kCFBooleanTrue : kCFBooleanFalse
        let error = AXUIElementSetAttributeValue(app, Self.attribute(flag) as CFString, value)
        return AXFlagResult.from(code: error.rawValue)
    }

    public func isOn(_ flag: AXAppFlag, pid: Int32) -> Bool {
        guard pid > 0 else { return false }
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, Self.timeout) == .success else { return false }
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(app, Self.attribute(flag) as CFString, &value) == .success,
            let value, CFGetTypeID(value) == CFBooleanGetTypeID()
        else { return false }
        return CFBooleanGetValue(unsafeDowncast(value, to: CFBoolean.self))
    }
}
