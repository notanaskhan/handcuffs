import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// Rev 2 item 2: the pid must belong to the bundle; ambiguity fails closed.
extension HCReachTests {
    @Test func reusedPIDOwnedByAnotherBundleIsNotRunningWithoutAX() throws {
        let ws = FakeWorkspace(
            apps: [RunningApp(pid: notesPID, bundleID: "com.apple.Safari", name: "Safari")],
            windows: [window(onScreen: true)])
        let ax = FakeAXCounter(count: 1)
        let result = try check(ws, ax)
        #expect(result.code == .notRunning)
        #expect(result.pid == nil)
        #expect(ax.calls.isEmpty)
        #expect(!ws.calls.contains(.windows(notesPID)))
    }

    @Test func pidWithNoBundleIsNotRunningWithoutAX() throws {
        let ws = FakeWorkspace(apps: [notesApp(bundleID: nil)], windows: [window(onScreen: true)])
        let ax = FakeAXCounter(count: 1)
        #expect(try check(ws, ax).code == .notRunning)
        #expect(ax.calls.isEmpty)
    }

    @Test func bundleIDMatchIsExact() throws {
        let ws = FakeWorkspace(
            apps: [notesApp(bundleID: "com.apple.notes")], windows: [window(onScreen: true)])
        let ax = FakeAXCounter(count: 1)
        #expect(try check(ws, ax).code == .notRunning)
        #expect(ax.calls.isEmpty)
    }

    @Test func nullPIDResolvesByBundleID() throws {
        let ws = FakeWorkspace(apps: [notesApp(pid: 812)], windows: [window(pid: 812, onScreen: true)])
        let ax = FakeAXCounter(count: 1)
        let result = try check(ws, ax, pid: nil)
        #expect(result.code == .ok)
        #expect(result.pid == 812)
        #expect(ax.calls.map(\.pid) == [812])
        #expect(ws.calls.contains(.runningApps(notesID)))
    }

    @Test func nullPIDAndNoRunningInstanceIsNotRunningWithoutAX() throws {
        let ws = FakeWorkspace(
            apps: [RunningApp(pid: 900, bundleID: "com.apple.Safari", name: "Safari")],
            windows: [window(pid: 900, onScreen: true)])
        let ax = FakeAXCounter(count: 1)
        let result = try check(ws, ax, pid: nil)
        #expect(result.code == .notRunning)
        #expect(result.pid == nil)
        #expect(ax.calls.isEmpty)
    }

    @Test func severalInstancesAndNoPIDFailClosedToOffSpace() throws {
        let ws = FakeWorkspace(
            apps: [notesApp(pid: 812), notesApp(pid: 813)],
            windows: [window(pid: 812, onScreen: true), window(pid: 813, onScreen: true)])
        let ax = FakeAXCounter(count: 1)
        let result = try check(ws, ax, pid: nil)
        #expect(result.code == .offSpace)
        #expect(result.pid == nil)
        #expect(ax.calls.isEmpty)
    }

    @Test func givenPIDIsVerifiedEvenWhenOtherInstancesRun() throws {
        let ws = FakeWorkspace(
            apps: [notesApp(pid: 812), notesApp(pid: 813)],
            windows: [window(pid: 812, onScreen: false), window(pid: 813, onScreen: true)])
        let ax = FakeAXCounter(count: 1)
        let result = try check(ws, ax, pid: 813)
        #expect(try check(ws, FakeAXCounter(count: 1), pid: 813) == result)
        #expect(result.code == .ok)
        #expect(result.pid == 813)
        #expect(ax.calls.map(\.pid) == [813])
    }

    @Test func windowsAreReadOnlyForTheVerifiedPID() throws {
        let ws = workspace([window(onScreen: true)])
        _ = try check(ws, FakeAXCounter(count: 1))
        let windowCalls = ws.calls.filter {
            if case .windows = $0 { return true }
            return false
        }
        #expect(windowCalls == [.windows(notesPID)])
    }
}
