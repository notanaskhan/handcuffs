import HCProtocol
import HCReach

/// Scripted `WorkspaceBackend` for tests: no window server, no TCC. Records every call.
public final class FakeWorkspace: WorkspaceBackend {
    public enum Call: Equatable {
        case runningApp(Int32)
        case runningApps(String)
        case windows(Int32)
        case stageManager
    }

    public var apps: [RunningApp]
    /// Windows by owner pid. A pid with no entry reports an empty list; `windowListAvailable = false`
    /// reports the list as unavailable (nil).
    public var windowsByPID: [Int32: [WindowFacts]]
    public var windowListAvailable = true
    public var stageManager: Bool?
    public private(set) var calls: [Call] = []

    public init(apps: [RunningApp] = [], windows: [WindowFacts] = [], stageManager: Bool? = false) {
        self.apps = apps
        self.windowsByPID = Dictionary(grouping: windows, by: \.ownerPID)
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

    /// Returns every scripted window, including other owners' if a test put them under this pid, so
    /// tests can check `Reach.check` filters by owner itself.
    public func windows(pid: Int32) -> [WindowFacts]? {
        calls.append(.windows(pid))
        return windowListAvailable ? windowsByPID[pid] ?? [] : nil
    }

    public func stageManagerActive() -> Bool? {
        calls.append(.stageManager)
        return stageManager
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
