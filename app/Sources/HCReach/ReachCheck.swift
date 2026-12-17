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
    /// windows ≥ 1 **and** window-server stage evidence (`stageEvidence`); with Stage Manager on or unknown an
    /// evidence window must also cover one of the app's AX window frames (`onStage`), since animation frames
    /// are on screen too. Otherwise the strongest evidence
    /// wins: minimized > fullscreen > off_stage > off_space. `nil` signals are never evidence, and any
    /// failure to read (AX count, window list) is `off_space`: never `ok` without evidence.
    ///
    /// - Throws: `ReachError.accessibilityNotTrusted` when the counter reports `.apiDisabled` (AX said so, or
    ///   the process trust check failed: `AXCountRead`); never mapped to a code (F029 shows the "grant
    ///   Accessibility" message). Any other count failure is `off_space`.
    public static func check(
        pid: Int32?, bundleID: String, workspace: some WorkspaceBackend, ax: some AXWindowCounter
    ) throws(ReachError) -> ReachResult {
        let target: Int32
        let launchDate: Date?
        if let pid {
            guard let app = workspace.runningApp(pid: pid), app.pid == pid, app.bundleID == bundleID else {
                return ReachResult(code: .notRunning, pid: nil, bundleID: bundleID, launchDate: nil)
            }
            target = pid
            launchDate = app.launchDate
        } else {
            let apps = workspace.runningApps(bundleID: bundleID).filter { $0.bundleID == bundleID }
            guard let first = apps.first else {
                return ReachResult(code: .notRunning, pid: nil, bundleID: bundleID, launchDate: nil)
            }
            guard apps.count == 1 else {
                return ReachResult(code: .offSpace, pid: nil, bundleID: bundleID, launchDate: nil)
            }
            target = first.pid
            launchDate = first.launchDate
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
            bundleID: bundleID, launchDate: launchDate)
    }

    /// Downgrades `ok` to `off_space` when the walk saw no root windows; every other code is unchanged.
    public static func reconcile(code: ReachCode, walkedRootWindows: Int) -> ReachCode {
        code == .ok && walkedRootWindows < 1 ? .offSpace : code
    }

    /// `ok` needs AX ≥ 1 and window-server stage evidence (`stageEvidence`, F179 (d): layer 0, on screen,
    /// alpha ≥ 0.5, on a display, not strip-shaped), whatever the Stage Manager preference says (any app can
    /// write it). With Stage Manager off that is enough and no per-window AX state is read. Otherwise the AX
    /// states are read once (time-boxed): `ok` then also needs an evidence window covering an AX frame
    /// (`onStage`: decides strip-to-stage animation frames); a forged AX frame can only remove `ok`. For the
    /// other codes the states are matched to CG windows by identical bounds; no unique match, or a window
    /// left unread, is unknown.
    private static func classify(pid: Int32, axCount: Int?, workspace: some WorkspaceBackend) -> ReachCode {
        guard let axCount, let all = workspace.windows(pid: pid) else { return .offSpace }
        let own = all.filter { $0.ownerPID == pid && $0.layer == 0 }
        let evidence = workspace.displays().map { stageEvidence(windows: all, pid: pid, displays: $0) } ?? []
        let stageManager = workspace.stageManagerActive()
        if axCount >= 1 && !evidence.isEmpty && stageManager == false { return .ok }
        let states = workspace.windowStates(pid: pid, timeout: axMessagingTimeout, budget: windowStateBudget)
        // Stage Manager on or unknown: an evidence window must also be one of the app's AX windows at size.
        if axCount >= 1 && onStage(visible: evidence, axFrames: states.compactMap(\.bounds)) { return .ok }
        let matched = own.compactMap { window -> AXWindowState? in
            let hits = states.filter { $0.bounds == window.bounds }
            return hits.count == 1 ? hits[0] : nil
        }
        if matched.contains(where: { $0.minimized == true }) { return .minimized }
        if matched.contains(where: { $0.fullscreen == true }) { return .fullscreen }
        if !own.isEmpty && stageManager == true { return .offStage }
        return .offSpace
    }

    /// F052's poll while bringing an app forward (contract Rev 6): the identity (a live `pid` with exactly
    /// `bundleID` and the same launch date) and the `ok` test, nothing else. Any failure to read is `notYet`,
    /// never `reachable`. With Stage Manager on or unknown, `ok` also needs `onStage` (a strip thumbnail is
    /// on screen too), so the app's AX window frames are read once per poll, time-boxed: the count uses
    /// `axTimeout`, the frame read `axTimeout` per element within `axTimeout` overall, so one poll costs at
    /// most about 3 × `axTimeout`. A partial frame read (fewer frames than AX windows, or a frame left
    /// unknown) is `notYet`.
    public static func reachableNow(
        pid: Int32, bundleID: String, launchDate: Date?, workspace: some WorkspaceBackend,
        ax: some AXWindowCounter, axTimeout: Double
    ) -> ReachNow {
        guard let app = workspace.runningApp(pid: pid), app.pid == pid, app.bundleID == bundleID,
            app.launchDate == launchDate
        else { return .gone }
        guard let count = try? ax.axWindowCount(pid: pid, timeout: axTimeout), count >= 1,
            let all = workspace.windows(pid: pid), let displays = workspace.displays()
        else { return .notYet }
        // F179 (d): the same window-server rule as `check` (one function, no copy: guardrail G9).
        let visible = stageEvidence(windows: all, pid: pid, displays: displays)
        guard !visible.isEmpty else { return .notYet }
        if workspace.stageManagerActive() == false { return .reachable }
        let states = workspace.windowStates(pid: pid, timeout: axTimeout, budget: axTimeout)
        let frames = states.compactMap(\.bounds)
        guard states.count >= count, frames.count == states.count else { return .notYet }
        return onStage(visible: visible, axFrames: frames) ? .reachable : .notYet
    }
}

/// One `Reach.reachableNow` poll.
public enum ReachNow: Sendable, Equatable {
    case reachable
    case notYet
    /// The process is gone, or its pid now belongs to another bundle or launch.
    case gone
}
