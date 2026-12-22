import Foundation
import HCProtocol

// reach-any (ADR 0069, human 2026-12-22: "it should be able to even if the window is not in the front"): what a
// bring-forward may do to the target's own windows before it activates it. Each step only ever touches the one
// verified target process the gate ticketed; the engine decides which steps run, from its own fresh reach
// check, and records them in the span. The real backend is `RealWindowRepair` (one file per API, pinned by
// BringForwardScan).

/// The window seam. Implementations make only the one request they're asked for and report whether it was sent.
public protocol WindowRepairBackend {
    /// Unhide the app (`NSRunningApplication.unhide()`), only while `pid` is still `bundleID`; true when sent.
    func unhideApp(pid: Int32, bundleID: String) -> Bool
    /// Un-minimize one of the app's minimized windows (AX `AXMinimized = false`); true when one was set.
    func unminimize(pid: Int32) -> Bool
    /// Ask the running app to reopen (Launch Services sends its reopen event to the running instance, which most
    /// apps answer by showing or making a window); only for the trusted copy of `bundleID` that is this very
    /// process. True when sent.
    func reopen(pid: Int32, bundleID: String) -> Bool
}

/// One window step the engine ran (closed values, logged as counts and names only).
public enum WindowRepairStep: String, Sendable, Equatable, CaseIterable {
    case unhide, unminimize, reopen
}

/// What the engine decided the target needs, from its own reach check (pure; tested).
public struct WindowRepairPlan: Sendable, Equatable {
    public var unhide = false
    public var unminimize = false
    public var reopen = false

    public init(unhide: Bool = false, unminimize: Bool = false, reopen: Bool = false) {
        self.unhide = unhide
        self.unminimize = unminimize
        self.reopen = reopen
    }

    public var isEmpty: Bool { !unhide && !unminimize && !reopen }

    /// Hidden → unhide; `minimized` → un-minimize one window; no window at all (no AX window and no layer-0
    /// window of its own in the window server, on any Space) → reopen. A count that couldn't be read never
    /// reopens (fail closed: nothing new is made from an unknown), and an app in the Stage Manager strip (it has
    /// window-server windows) is never asked to reopen (AppKit would make an untitled document).
    public static func plan(code: ReachCode, hidden: Bool, axWindows: Int?, serverWindows: Int?)
        -> WindowRepairPlan
    {
        WindowRepairPlan(
            unhide: hidden, unminimize: code == .minimized, reopen: axWindows == 0 && serverWindows == 0)
    }
}

extension BringForward {
    /// Runs the plan's steps in a fixed order (unhide, un-minimize, reopen); returns the ones that were sent. A
    /// stop (the latch, this run's cancel, an abort) is read before each step: nothing more is sent after it
    /// (security review MEDIUM).
    func repair(_ plan: WindowRepairPlan, pid: Int32, bundleID: String, inFlight: Bool) -> [WindowRepairStep]
    {
        guard let windows, !plan.isEmpty else { return [] }
        var done: [WindowRepairStep] = []
        if plan.unhide, !halted(inFlight: inFlight), windows.unhideApp(pid: pid, bundleID: bundleID) {
            done.append(.unhide)
        }
        if plan.unminimize, !halted(inFlight: inFlight), windows.unminimize(pid: pid) {
            done.append(.unminimize)
        }
        if plan.reopen, !halted(inFlight: inFlight), windows.reopen(pid: pid, bundleID: bundleID) {
            done.append(.reopen)
        }
        return done
    }

    /// The stop latch, this run's cancel, an abort with nothing in flight, or (`inFlight`) this run's abort.
    func halted(inFlight: Bool) -> Bool {
        let now = stopped()
        return lock.withLock { now || stopMark || (inFlight && (flight?.aborted ?? true)) }
    }
}
