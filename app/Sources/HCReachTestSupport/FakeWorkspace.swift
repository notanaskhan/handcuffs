import HCProtocol
import HCReach

/// One scripted window: what the window server reports, plus the AX state its AX window reports.
public struct FakeWindow: Sendable, Equatable {
    public var facts: WindowFacts
    public var minimized: Bool?
    public var fullscreen: Bool?

    public init(facts: WindowFacts, minimized: Bool? = nil, fullscreen: Bool? = nil) {
        self.facts = facts
        self.minimized = minimized
        self.fullscreen = fullscreen
    }

    public var axState: AXWindowState {
        AXWindowState(bounds: facts.bounds, minimized: minimized, fullscreen: fullscreen)
    }
}

/// Scripted `WorkspaceBackend` for tests: no window server, no TCC. Records every call.
public final class FakeWorkspace: WorkspaceBackend {
    public enum Call: Equatable {
        case runningApp(Int32)
        case runningApps(String)
        case windows(Int32)
        case stageManager
        case windowStates(pid: Int32, timeout: Double, budget: Double)
    }

    public var apps: [RunningApp]
    /// Windows by the pid they are reported under. A pid with no entry reports an empty list;
    /// `windowListAvailable = false` reports the list as unavailable (nil).
    public var windowsByPID: [Int32: [FakeWindow]]
    public var windowListAvailable = true
    public var stageManager: Bool?
    /// When set, replaces the AX states derived from the scripted windows.
    public var statesOverride: [AXWindowState]?
    /// F179 (d): the active displays (default: one 1512×982 display at the origin, the batch A Mac); nil
    /// reports them unreadable. Counted separately so `calls` stays as F026 tests expect.
    public var displayFrames: [Rect]? = [Rect(x: 0, y: 0, w: 1512, h: 982)]
    public private(set) var displaysCalls = 0
    public private(set) var calls: [Call] = []

    public init(apps: [RunningApp] = [], windows: [FakeWindow] = [], stageManager: Bool? = false) {
        self.apps = apps
        self.windowsByPID = Dictionary(grouping: windows, by: \.facts.ownerPID)
        self.stageManager = stageManager
    }

    public func runningApp(pid: Int32) -> RunningApp? {
        calls.append(.runningApp(pid))
        return apps.first { $0.pid == pid }
    }

    public func runningApps(bundleID: String) -> [RunningApp] {
        calls.append(.runningApps(bundleID))
        return apps.filter { $0.bundleID == bundleID }
    }

    /// Returns every window scripted under this pid, including other owners' if a test put them there,
    /// so tests can check `Reach.check` filters by owner itself.
    public func windows(pid: Int32) -> [WindowFacts]? {
        calls.append(.windows(pid))
        return windowListAvailable ? (windowsByPID[pid] ?? []).map(\.facts) : nil
    }

    public func stageManagerActive() -> Bool? {
        calls.append(.stageManager)
        return stageManager
    }

    public func displays() -> [Rect]? {
        displaysCalls += 1
        return displayFrames
    }

    /// The count of `windows(pid:)` calls (F179: the pre-act check reads fresh every time).
    public var windowsCalls: Int {
        calls.filter {
            if case .windows = $0 { return true }
            return false
        }.count
    }

    public func windowStates(pid: Int32, timeout: Double, budget: Double) -> [AXWindowState] {
        calls.append(.windowStates(pid: pid, timeout: timeout, budget: budget))
        return statesOverride ?? (windowsByPID[pid] ?? []).map(\.axState)
    }

    public var windowStateCalls: [Call] {
        calls.filter {
            if case .windowStates = $0 { return true }
            return false
        }
    }
}

/// Scripted `AXWindowCounter`. Records the pid and timeout of every call.
public final class FakeAXCounter: AXWindowCounter {
    public var result: Result<Int, AXCountError>
    public private(set) var calls: [(pid: Int32, timeout: Double)] = []

    public init(count: Int) {
        result = .success(count)
    }

    public init(error: AXCountError) {
        result = .failure(error)
    }

    public func axWindowCount(pid: Int32, timeout: Double) throws(AXCountError) -> Int {
        calls.append((pid, timeout))
        return try result.get()
    }
}
