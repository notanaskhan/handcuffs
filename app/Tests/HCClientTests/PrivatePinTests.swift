import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import HCReachTestSupport
import Testing

@testable import HCClient
@testable import HCReach

/// F042 Rev 3: the defensive pin check. In Private mode an `ok` reach whose pid is nil, or whose verified
/// bundle isn't the private app, is never walked; the client sends the no-elements observation instead.
/// Reach itself never returns such a result, so it is injected here.
extension HCClientTests {
    enum Unpinned: CaseIterable, Sendable {
        case noPid, otherBundle

        var reach: ReachResult {
            switch self {
            case .noPid: ReachResult(code: .ok, pid: nil, bundleID: appID, launchDate: nil)
            case .otherBundle: ReachResult(code: .ok, pid: appPID, bundleID: otherID, launchDate: nil)
            }
        }

        var code: ReachCode { self == .noPid ? .offSpace : .notRunning }
    }

    @Test(arguments: Unpinned.allCases)
    func anUnpinnedOkReachIsNeverWalked(_ unpinned: Unpinned) throws {
        let scene = Scene()
        let outbox = Outbox()
        let refusals = Refusals()
        let injected = unpinned.reach
        let service = ObserveService(
            workspace: LoggingWorkspace(inner: scene.workspace, log: scene.log),
            counter: LoggingCounter(inner: scene.counter, log: scene.log),
            backend: LoggingBackend(inner: scene.backend, log: scene.log), clock: ContinuousClock(),
            send: { outbox.send($0) }, terminate: { outbox.terminate($0) },
            privateMode: PrivateLatch(environment: [PrivateLatch.environmentKey: appID]),
            refused: { refusals.add() }, reachOverride: { _, _ throws(ReachError) in injected })
        let body = try #require(observeNow(service, try privateBody(privateApp: appID)))
        #expect(scene.backend.calls.isEmpty && !scene.log.entries.contains("ax"))
        #expect(body.reach == unpinned.code && body.app.pid == nil && body.elements.isEmpty)
        #expect(body.app.bundleId == appID && body.walkUs == 0 && body.window == nil)
        #expect(refusals.total == 0 && outbox.exits.isEmpty)
    }

    @Test func outsidePrivateModeTheInjectedOkReachIsWalked() throws {
        // The control: the same injection without Private mode walks, so the test above sees the pin check.
        let scene = Scene()
        let injected = ReachResult(code: .ok, pid: appPID, bundleID: appID, launchDate: nil)
        let service = ObserveService(
            workspace: scene.workspace, counter: scene.counter,
            backend: LoggingBackend(inner: scene.backend, log: scene.log), clock: ContinuousClock(),
            send: { _ in }, terminate: { _ in }, reachOverride: { _, _ throws(ReachError) in injected })
        let body = try #require(observeNow(service, try observeBody()))
        #expect(body.reach == .ok && !body.elements.isEmpty && !scene.backend.calls.isEmpty)
    }
}
