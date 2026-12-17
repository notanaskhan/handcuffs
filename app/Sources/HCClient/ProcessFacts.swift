import Darwin
import Foundation
import HCInput
import HCReach

/// Who a pid is, as far as the held-input file cares (F033): the app's bundle id and its launch time in
/// whole milliseconds since 1970 (`NSRunningApplication.launchDate`, rounded down). Either may be unknown.
public struct AppIdentity: Equatable, Sendable {
    public var bundle: String?
    public var launchMs: Int64?

    public init(bundle: String?, launchMs: Int64?) {
        self.bundle = bundle
        self.launchMs = launchMs
    }
}

public enum ProcessFacts {
    /// Whole milliseconds since 1970, rounded down, so a stored value compares exactly.
    public static func millis(_ date: Date) -> Int64 {
        Int64((date.timeIntervalSince1970 * 1000).rounded(.down))
    }

    /// When `pid` started, in whole ms since 1970; nil when there is no such process or the read failed.
    public static func startMillis(pid: Int32) -> Int64? {
        if case .started(let ms) = processStart(pid: pid) { return ms }
        return nil
    }

    /// F064 (ADR 0039): when `pid` started, three ways, from `sysctl` `CTL_KERN/KERN_PROC/KERN_PROC_PID`
    /// (`kp_proc.p_starttime`). An empty answer, another pid's record or `ESRCH` is `.noProcess`; any other
    /// failure is `.unknown` (never proof that the pid was reused).
    /// sysctl(3): https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man3/sysctl.3.html
    public static func processStart(pid: Int32) -> ProcessStart {
        guard pid > 0 else { return .noProcess }
        var info = kinfo_proc()
        var size = MemoryLayout<kinfo_proc>.stride
        var name: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, pid]
        guard sysctl(&name, 4, &info, &size, nil, 0) == 0 else {
            return errno == ESRCH ? .noProcess : .unknown
        }
        guard size > 0, info.kp_proc.p_pid == pid else { return .noProcess }
        let start = info.kp_proc.p_un.__p_starttime
        return .started(Int64(start.tv_sec) * 1000 + Int64(start.tv_usec) / 1000)
    }
}

/// A workspace's view of a pid as an `AppIdentity`. `@unchecked Sendable`: the real workspace reads
/// `NSRunningApplication`, which is safe off the main thread; fakes are lock-protected.
public struct WorkspaceIdentity<Workspace: WorkspaceBackend>: @unchecked Sendable {
    public let workspace: Workspace

    public init(_ workspace: Workspace) {
        self.workspace = workspace
    }

    public func identity(_ pid: Int32) -> AppIdentity? {
        workspace.runningApp(pid: pid).map {
            AppIdentity(bundle: $0.bundleID, launchMs: $0.launchDate.map(ProcessFacts.millis))
        }
    }
}
