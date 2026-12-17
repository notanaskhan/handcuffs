import Dispatch
import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F029: the client's observe handler. Reach first (on the observe queue), walk only when ok, reconcile,
/// then refs, fingerprints, gen, walk_us and truncated into one observation.
extension HCClientTests {
    @Test func reachRunsBeforeTheWalk() throws {
        let scene = Scene()
        let body = try #require(observeNow(scene.service(Outbox()), try observeBody()))
        #expect(body.reach == .ok)
        let entries = scene.log.entries
        let firstAX = try #require(entries.firstIndex(of: "ax"))
        let count = try #require(entries.firstIndex(of: "count"))
        #expect(count < firstAX)
        #expect(entries[..<firstAX].contains("workspace"))
        #expect(scene.counter.calls.map(\.pid) == [appPID])
    }

    enum Unreachable: CaseIterable, Sendable {
        case notRunning, offScreen, twoInstances

        var scene: Scene {
            switch self {
            case .notRunning: Scene(apps: [])
            case .offScreen: Scene(onScreen: false)
            case .twoInstances:
                Scene(apps: [
                    RunningApp(pid: appPID, bundleID: appID, name: "Sample"),
                    RunningApp(pid: appPID + 1, bundleID: appID, name: "Sample"),
                ])
            }
        }

        var code: Reach { self == .notRunning ? .notRunning : .offSpace }
    }

    @Test(arguments: Unreachable.allCases)
    func neverWalksWhenNotReachable(_ unreachable: Unreachable) throws {
        let scene = unreachable.scene
        let body = try #require(observeNow(scene.service(Outbox()), try observeBody()))
        #expect(body.reach == unreachable.code)
        #expect(scene.backend.calls.isEmpty)
        #expect(!scene.log.entries.contains("ax"))
        #expect(body.elements.isEmpty && body.window == nil && body.walkUs == 0 && !body.truncated)
        #expect(body.capability == .axPartial)
        #expect(body.app.bundleId == appID)
    }

    @Test func severalInstancesReportANullPid() throws {
        let scene = Scene(apps: [
            RunningApp(pid: appPID, bundleID: appID, name: "Sample"),
            RunningApp(pid: appPID + 1, bundleID: appID, name: "Sample"),
        ])
        let body = try #require(observeNow(scene.service(Outbox()), try observeBody()))
        #expect(body.reach == .offSpace && body.app.pid == nil)
    }

    @Test func zeroWalkedWindowsReconcileToOffSpace() throws {
        let scene = Scene(tree: false)
        let body = try #require(observeNow(scene.service(Outbox()), try observeBody()))
        #expect(body.reach == .offSpace)
        #expect(body.elements.isEmpty && body.walkUs == 0)
        #expect(!scene.backend.calls.isEmpty)  // it did walk: reach was ok until the walk saw no window
    }

    @Test func elementsCarryRefsAndFingerprintsFromTheWalk() throws {
        let scene = Scene()
        let body = try #require(observeNow(scene.service(Outbox()), try observeBody()))
        let expected = ObservationRows.elements(
            from: Walker.walk(pid: appPID, backend: Scene.form(title: "Sign up", tree: true)).rows)
        #expect(body.elements == expected)
        #expect(body.elements.map(\.ref) == (1...expected.count).map { "e\($0)" })
        #expect(body.elements.allSatisfy { $0.fingerprint.hasPrefix("fp_") && $0.fingerprint.count == 19 })
        let password = try #require(body.elements.first { $0.label == "Password" })
        #expect(password.secure && password.value == nil)
        #expect(!scene.backend.requested(.value, at: 4))
        #expect(body.app == AppRef(bundleId: appID, pid: Int(appPID), name: "Sample"))
        #expect(body.window == WindowInfo(title: "Sign up", frame: Rect(x: 100, y: 100, w: 800, h: 600)))
        #expect(body.capability == .axRich)
    }

    @Test func walkMicrosAndTruncationAreMapped() throws {
        let scene = Scene()
        let clock = StepClock()
        scene.backend.onCall = { _ in clock.advance(by: .milliseconds(5)) }
        let body = try #require(
            observeNow(scene.service(Outbox(), clock: clock), try observeBody(budget: 100)))
        #expect(body.reach == .ok)
        #expect(body.truncated)  // the 100 ms budget ran out after the window row, inside its subtree
        #expect(!body.elements.isEmpty)
        #expect(body.walkUs == Int64(scene.backend.calls.count) * 5_000)
        #expect(body.capability == .axPartial)
    }

    @Test func walkBudgetNeverExceeds250ms() throws {
        let scene = Scene()
        let clock = StepClock()
        scene.backend.onCall = { _ in clock.advance(by: .milliseconds(10)) }
        let body = try #require(
            observeNow(scene.service(Outbox(), clock: clock), try observeBody(budget: 5000)))
        #expect(body.walkUs <= 260_000)
        #expect(ObserveService.maxWalkBudgetMs == 250)
    }

    @Test func genCountsEveryObservationReachableOrNot() throws {
        let scene = Scene()
        let service = scene.service(Outbox())
        let first = try #require(observeNow(service, try observeBody()))
        let second = try #require(observeNow(service, try observeBody(bundle: "com.example.Missing")))
        let third = try #require(observeNow(service, try observeBody()))
        #expect([first.gen, second.gen, third.gen] == [1, 2, 3])
        #expect(second.reach == .notRunning)
    }

    @Test func longWindowTitlesAreCutToTheWireLimit() throws {
        let scene = Scene(windowTitle: String(repeating: "é", count: 400))
        let body = try #require(observeNow(scene.service(Outbox()), try observeBody()))
        #expect(body.window?.title?.unicodeScalars.count == 255)
    }
}
