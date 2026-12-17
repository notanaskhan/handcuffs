import Foundation

// fix-ax-trust (batch A, "F029 Accessibility off"): the AX window count's decisions, kept apart from the
// real backend so tests drive them with fakes. On macOS 27.2 an untrusted process does not get
// kAXErrorAPIDisabled back from the count, so the error code alone can't tell "not trusted" from "this app
// didn't answer". The process trust check (the real seam: AXIsProcessTrusted, which never prompts) can.

/// Raw `AXError` codes the count tells apart (AXError.h, macOS 27.3 SDK).
public enum AXCode {
    public static let success: Int32 = 0
    /// `kAXErrorCannotComplete`: messaging failed (timeout, dead app; on 27.2 also an untrusted caller).
    public static let cannotComplete: Int32 = -25_204
    public static let attributeUnsupported: Int32 = -25_205
    /// `kAXErrorAPIDisabled`: this process (or, from macOS 27.3, this process for this app) isn't trusted.
    public static let apiDisabled: Int32 = -25_211
    public static let noValue: Int32 = -25_212
}

/// The count flow with each OS call passed in. Trust is read up front (a fast local call: about 0.4 µs
/// warm, measured on 27.2) so an untrusted process makes no AX call at all, whatever error or empty value
/// AX would give it; and again after any failure, so access withdrawn mid-call is still reported. At most
/// two trust reads, one timeout set and one count per call: latency stays bounded by the messaging timeout.
public enum AXCountRead {
    /// - Parameters:
    ///   - trusted: whether this process is trusted for Accessibility. Must never prompt.
    ///   - setTimeout: sets the app element's messaging timeout; returns the raw `AXError`.
    ///   - read: counts `kAXWindowsAttribute`; returns the raw `AXError` and the count.
    /// - Throws: `.apiDisabled` when untrusted (before or after a failure) or on `kAXErrorAPIDisabled`;
    ///   `.failed(code)` for any other error while trusted. Unsupported / no value count as zero windows.
    public static func count(
        trusted: () -> Bool, setTimeout: () -> Int32, read: () -> (code: Int32, count: Int)
    ) throws(AXCountError) -> Int {
        guard trusted() else { throw .apiDisabled }
        let timeoutCode = setTimeout()
        guard timeoutCode == AXCode.success else { throw failure(timeoutCode, trusted: trusted) }
        let (code, count) = read()
        switch code {
        case AXCode.success: return max(0, count)
        case AXCode.attributeUnsupported, AXCode.noValue: return 0
        default: throw failure(code, trusted: trusted)
        }
    }

    /// A failed call: `.apiDisabled` when AX says so or the process is no longer trusted, else `.failed`.
    static func failure(_ code: Int32, trusted: () -> Bool) -> AXCountError {
        code == AXCode.apiDisabled || !trusted() ? .apiDisabled : .failed(code)
    }
}
