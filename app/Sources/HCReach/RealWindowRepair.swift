import Foundation

/// The real `WindowRepairBackend` (reach-any, ADR 0070): one file per API (RealUnhide, RealAXUnminimize,
/// RealReopen). Built only by the client's bring-forward wiring; never called by tests.
public struct RealWindowRepair: WindowRepairBackend {
    /// The launch path's trusted location for a bundle id (`LaunchTrust.trustedURL`), or nil.
    private let trustedURL: @Sendable (String) -> URL?

    public init(trustedURL: @escaping @Sendable (String) -> URL?) {
        self.trustedURL = trustedURL
    }

    public func unhideApp(pid: Int32, bundleID: String) -> Bool {
        RealUnhide.request(pid: pid, bundleID: bundleID)
    }

    public func unminimize(pid: Int32) -> Bool { RealAXUnminimize.unminimize(pid: pid) }

    public func reopen(pid: Int32, bundleID: String) -> Bool {
        RealReopen.reopen(pid: pid, bundleID: bundleID, trusted: trustedURL(bundleID))
    }
}
