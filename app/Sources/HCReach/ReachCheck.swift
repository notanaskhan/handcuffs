import HCProtocol

/// A reach decision plus the pid it was verified against (nil unless the identity checks passed).
public struct ReachResult: Sendable, Equatable {
    public let code: ReachCode
    public let pid: Int32?
}

extension Reach {
    /// Messaging timeout for the AX window count, in seconds (Rev 2 item 5).
    public static let axMessagingTimeout: Double = 0.150

    /// Red stub: implemented in the next commit.
    public static func check(
        pid: Int32?, bundleID: String, workspace: some WorkspaceBackend, ax: some AXWindowCounter
    ) throws(ReachError) -> ReachResult {
        ReachResult(code: .ok, pid: pid)
    }

    /// Red stub: implemented in the next commit.
    public static func reconcile(code: ReachCode, walkedRootWindows: Int) -> ReachCode {
        code
    }
}

extension ReachResult {
    /// Red stub: implemented in the next commit.
    public func reconciled(walkedRootWindows: Int) -> ReachResult {
        self
    }
}
