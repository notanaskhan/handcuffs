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

    public init(pid: Int32, bundleID: String?, name: String) {
        self.pid = pid
        self.bundleID = bundleID
        self.name = name
    }
}

/// One window owned by a process, from the window server, plus AX state where it could be read.
/// `minimized` and `fullscreen` are `nil` when not detectable; `nil` is never evidence for any code.
public struct WindowFacts: Sendable, Equatable {
    public var ownerPID: Int32
    public var onScreen: Bool
    /// Window-server layer; 0 is the normal application window layer.
    public var layer: Int
    public var bounds: Rect
    public var minimized: Bool?
    public var fullscreen: Bool?

    public init(
        ownerPID: Int32, onScreen: Bool, layer: Int, bounds: Rect, minimized: Bool? = nil,
        fullscreen: Bool? = nil
    ) {
        self.ownerPID = ownerPID
        self.onScreen = onScreen
        self.layer = layer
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
