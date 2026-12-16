import Foundation
import HCProtocol

/// A reach decision plus the pid it was verified against. `pid` is nil unless the identity checks passed
/// (a live process with that pid owns exactly the requested bundle id). Only `Reach.check` makes one.
public struct ReachResult: Sendable, Equatable {
    public let code: ReachCode
    public let pid: Int32?
    /// The bundle id the check was made for.
    public let bundleID: String
    /// Launch date of the verified process (nil when not verified or unknown), for later pid-reuse checks.
    public let launchDate: Date?

    /// The walk race (finding 15): if the walker then sees zero root windows, `ok` becomes `off_space`.
    /// F029 calls this after every walk; the verified pid is kept.
    public func reconciled(walkedRootWindows: Int) -> ReachResult {
        ReachResult(
            code: Reach.reconcile(code: code, walkedRootWindows: walkedRootWindows), pid: pid,
            bundleID: bundleID, launchDate: launchDate)
    }
}

extension Reach {
    /// Messaging timeout for the AX window count, in seconds (contract Rev 2 item 5).
    public static let axMessagingTimeout: Double = 0.150
    /// Overall budget for the per-window AX state reads, in seconds (security review).
    public static let windowStateBudget: Double = 0.300

    /// Reachability of `bundleID` (and `pid`, when given), checked fresh before every walk (finding 15).
    ///
    /// Identity first, with no AX call: a pid owned by another bundle (pid reuse) or no running instance
    /// → `not_running`; no pid and several instances → `off_space` (fail closed). Then `ok` needs AX
    /// windows ≥ 1 **and** a layer-0 on-screen window owned by the pid. Otherwise the strongest evidence
    /// wins: minimized > fullscreen > off_stage > off_space. `nil` signals are never evidence, and any
    /// failure to read (AX count, window list) is `off_space`: never `ok` without evidence.
    ///
    /// - Throws: `ReachError.accessibilityNotTrusted` when AX reports the API disabled; never mapped to a
    ///   code (F029 shows the "grant Accessibility" message).
    public static func check(
        pid: Int32?, bundleID: String, workspace: some WorkspaceBackend, ax: some AXWindowCounter
    ) throws(ReachError) -> ReachResult {
        let target: Int32
        if let pid {
            guard let app = workspace.runningApp(pid: pid), app.pid == pid, app.bundleID == bundleID else {
                return ReachResult(code: .notRunning, pid: nil, bundleID: bundleID, launchDate: nil)
            }
            target = pid
        } else {
            let apps = workspace.runningApps(bundleID: bundleID).filter { $0.bundleID == bundleID }
            guard let first = apps.first else {
                return ReachResult(code: .notRunning, pid: nil, bundleID: bundleID, launchDate: nil)
            }
            guard apps.count == 1 else {
                return ReachResult(code: .offSpace, pid: nil, bundleID: bundleID, launchDate: nil)
            }
            target = first.pid
        }
        let axCount: Int?
        do {
            axCount = try ax.axWindowCount(pid: target, timeout: axMessagingTimeout)
        } catch .apiDisabled {
            throw .accessibilityNotTrusted
        } catch {
            axCount = nil
        }
        return ReachResult(
            code: classify(pid: target, axCount: axCount, workspace: workspace), pid: target,
            bundleID: bundleID, launchDate: nil)
    }

    /// Downgrades `ok` to `off_space` when the walk saw no root windows; every other code is unchanged.
    public static func reconcile(code: ReachCode, walkedRootWindows: Int) -> ReachCode {
        code == .ok && walkedRootWindows < 1 ? .offSpace : code
    }

    private static func classify(pid: Int32, axCount: Int?, workspace: some WorkspaceBackend) -> ReachCode {
        guard let axCount, let all = workspace.windows(pid: pid) else { return .offSpace }
        let own = all.filter { $0.ownerPID == pid && $0.layer == 0 }
        if axCount >= 1 && own.contains(where: \.onScreen) { return .ok }
        if !own.isEmpty && workspace.stageManagerActive() == true { return .offStage }
        return .offSpace
    }
}
