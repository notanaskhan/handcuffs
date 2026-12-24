import Foundation

/// What one app flag write came to (F065, ADR 0017; ADR 0082). Codes only, never a message.
public enum AXFlagResult: Equatable, Sendable {
    case ok
    /// kAXErrorAPIDisabled (-25211): this process is not trusted for Accessibility.
    case untrusted
    /// attributeUnsupported (-25205), notImplemented (-25208) or illegalArgument (-25201).
    case unsupported(Int32)
    /// kAXErrorCannotComplete (-25204): the call timed out, so the app may still have received it.
    case maybeApplied
    /// Any other AXError.
    case failed(Int32)

    /// Maps a raw `AXError` value.
    public static func from(code: Int32) -> AXFlagResult {
        switch code {
        case 0: .ok
        case -25_211: .untrusted
        case -25_205, -25_208, -25_201: .unsupported(code)
        case -25_204: .maybeApplied
        default: .failed(code)
        }
    }
}

/// The app-element flags that make an app build its full accessibility tree (closed on purpose: there is no
/// attribute-name parameter, so nothing else can be written through the backend).
/// - `manualAccessibility`: Electron's `AXManualAccessibility` (F065, ADR 0017).
/// - `enhancedUserInterface`: `AXEnhancedUserInterface`, which Chromium browsers read (ADR 0082, the browser
///   trial's option a): their web content's tree is built only while an assistive technology asks.
public enum AXAppFlag: String, Sendable, Hashable, Comparable, CaseIterable {
    case manualAccessibility = "manual"
    case enhancedUserInterface = "enhanced"

    public static func < (lhs: AXAppFlag, rhs: AXAppFlag) -> Bool { lhs.rawValue < rhs.rawValue }
}

extension AXFlagBackend {
    /// F065's write: Electron's flag.
    public func setManualAccessibility(pid: Int32, on: Bool) -> AXFlagResult {
        set(.manualAccessibility, pid: pid, on: on)
    }
}

/// The only writes the client makes to another app's accessibility tree (F065, ADR 0082): one `AXAppFlag` on
/// the application element. Tests use a fake from HCAccessTestSupport.
public protocol AXFlagBackend: Sendable {
    /// `AXIsProcessTrusted()` in the real backend. Never prompts.
    func isTrusted() -> Bool
    /// Sets `flag` to `on` on the app element of `pid`, after a 0.15 s messaging timeout on that element. One
    /// IPC call.
    func set(_ flag: AXAppFlag, pid: Int32, on: Bool) -> AXFlagResult
    /// Whether `flag` reads as true on the app element of `pid` (one IPC call; Electron's never reads as on).
    func isOn(_ flag: AXAppFlag, pid: Int32) -> Bool
}
