import Foundation

/// What one `AXManualAccessibility` write came to (F065, ADR 0017). Codes only, never a message.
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

/// The only write the client makes to another app's accessibility tree (F065): Electron's
/// `AXManualAccessibility` on the application element. Closed on purpose: there is no attribute-name
/// parameter, so nothing else can be written through it. Tests use a fake from HCAccessTestSupport.
public protocol AXFlagBackend: Sendable {
    /// `AXIsProcessTrusted()` in the real backend. Never prompts.
    func isTrusted() -> Bool
    /// Sets `AXManualAccessibility` to `on` on the app element of `pid`, after a 0.15 s messaging timeout on
    /// that element. One IPC call.
    func setManualAccessibility(pid: Int32, on: Bool) -> AXFlagResult
}
