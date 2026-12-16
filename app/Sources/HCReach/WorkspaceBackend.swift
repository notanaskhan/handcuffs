import Foundation
import HCProtocol

// HCReach (F026): a read-only reachability report per observation (plan.md § 5, spike background.md
// findings 2, 12, 15). It depends on HCProtocol only, never HCAccess (plan.md § 2.2). Nothing here acts
// on, raises or moves a window.

/// The wire reach code. The enum itself lives in HCProtocol (`Reach`); this alias names it for readers.
public typealias ReachCode = Reach

/// One running process, as the OS reports it. Raw facts only.
public struct RunningApp: Sendable, Equatable {
    public var pid: Int32
    /// nil when the process has no bundle (never matches a requested bundle id).
    public var bundleID: String?
    public var name: String
    /// When the process launched (NSRunningApplication.launchDate), nil when unknown. Carried in
    /// `ReachResult` so later steps can detect pid reuse.
    public var launchDate: Date?

    public init(pid: Int32, bundleID: String?, name: String, launchDate: Date? = nil) {
        self.pid = pid
        self.bundleID = bundleID
        self.name = name
        self.launchDate = launchDate
    }
}

/// One window owned by a process, as the window server reports it.
public struct WindowFacts: Sendable, Equatable {
    public var ownerPID: Int32
    public var onScreen: Bool
    /// Window-server layer; 0 is the normal application window layer.
    public var layer: Int
    public var bounds: Rect

    public init(ownerPID: Int32, onScreen: Bool, layer: Int, bounds: Rect) {
        self.ownerPID = ownerPID
        self.onScreen = onScreen
        self.layer = layer
        self.bounds = bounds
    }
}

/// AX state of one of the app's AX windows. Every field is `nil` when it could not be read; `nil` is
/// never evidence for any code. `Reach.check` matches it to a CG window by identical bounds.
public struct AXWindowState: Sendable, Equatable {
    public var bounds: Rect?
    public var minimized: Bool?
    public var fullscreen: Bool?

    public init(bounds: Rect?, minimized: Bool?, fullscreen: Bool?) {
        self.bounds = bounds
        self.minimized = minimized
        self.fullscreen = fullscreen
    }
}

/// The read-only OS seam. Implementations report facts and make no decisions; `Reach.check` decides.
public protocol WorkspaceBackend {
    /// The live process with this pid, or nil if none (or it has terminated).
    func runningApp(pid: Int32) -> RunningApp?
    /// Every live process with this bundle id.
    func runningApps(bundleID: String) -> [RunningApp]
    /// Windows owned by `pid`, or nil when the window list is unavailable.
    func windows(pid: Int32) -> [WindowFacts]?
    /// Whether Stage Manager is on, or nil when unknown.
    func stageManagerActive() -> Bool?
    /// AX state of the app's windows. Must apply `timeout` (seconds) as the messaging timeout on the app
    /// element and on **each** window element before reading it (the timeout is per element), and stop
    /// reading once `budget` seconds have passed: windows not read are left out (unknown). Only called
    /// when the outcome is not already `ok`.
    func windowStates(pid: Int32, timeout: Double, budget: Double) -> [AXWindowState]
}

/// The time-boxed per-window read loop shared by real backends, kept free of AX so tests can drive it.
public enum WindowStateReads {
    /// For each window in order: stop if `budget` seconds have passed since `start`; apply `timeout` with
    /// `setTimeout` (skip the window if that fails); then `read` it.
    public static func collect<Window>(
        _ windows: [Window], timeout: Double, budget: Double, start: Double, now: () -> Double,
        setTimeout: (Window, Double) -> Bool, read: (Window) -> AXWindowState
    ) -> [AXWindowState] {
        var states: [AXWindowState] = []
        for window in windows {
            guard now() - start < budget else { break }
            guard setTimeout(window, timeout) else { continue }
            states.append(read(window))
        }
        return states
    }
}

/// Why an AX window count failed.
public enum AXCountError: Error, Equatable, Sendable {
    /// `kAXErrorAPIDisabled`: this process is not trusted for Accessibility.
    case apiDisabled
    /// Any other `AXError` raw value.
    case failed(Int32)
}

/// Counts an app's AX windows (`kAXWindowsAttribute`). Its own tiny seam so HCReach needs no HCAccess.
public protocol AXWindowCounter {
    /// Must apply `timeout` (seconds) as the app element's messaging timeout before reading.
    func axWindowCount(pid: Int32, timeout: Double) throws(AXCountError) -> Int
}

/// Errors `Reach.check` refuses to map to a reach code.
public enum ReachError: Error, Equatable, Sendable {
    /// Accessibility is not granted. The caller shows the "grant Accessibility" message (F029).
    case accessibilityNotTrusted
}
